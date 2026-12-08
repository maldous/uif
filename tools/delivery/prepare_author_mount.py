#!/usr/bin/env python3
"""No-start CLI for the exact Foo author receiver."""

from argparse import ArgumentParser
import json
from pathlib import Path
import sys

from uif.stokowski_ordinary_author_mount import inspect_bound_ingress, render_mount_bundle
from uif.stokowski_trial_author_transport import OrdinaryAuthorEndpoint


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--issue", required=True)
    parser.add_argument("--scope-sha256", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("inspect")
    bundle = sub.add_parser("bundle")
    for field in ("configuration", "package", "publication-source"):
        bundle.add_argument("--" + field, required=True, type=Path)
        bundle.add_argument("--" + field + "-sha256", required=True)
    bundle.add_argument("--group", required=True)
    args = parser.parse_args()
    target = OrdinaryAuthorEndpoint(Path("/run/uif-ordinary-author", args.issue, "owner.sock"),
                                    0, 1000, args.issue, args.scope_sha256)
    if args.command == "inspect":
        result = inspect_bound_ingress(target)
        print(json.dumps(result, sort_keys=True))
        return 0 if result["status"] == "listener-bound" else 1
    values = vars(args)
    for key in ("issue", "scope_sha256", "command"):
        del values[key]
    render_mount_bundle(target, **values, output=sys.stdout.buffer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
