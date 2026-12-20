#!/usr/bin/python3 -I
"""Publisher-only verification for an accepted one-document change."""
import argparse
import json
from pathlib import Path
import re
import sys

# Use the release's sibling modules, never modules from the worktree.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import github_destination
import linear_destination


def handoff(args):
    if not re.fullmatch(r"[A-Z][A-Z0-9]*-[1-9][0-9]*", args.issue):
        raise ValueError("invalid issue")
    if not re.fullmatch(r"(?:feature/|itervox/)" + re.escape(args.issue.lower())
                        + r"(?:-[a-z0-9-]+)?", args.branch.lower()):
        raise ValueError("issue and branch disagree")
    if not re.fullmatch(r"docs/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+[.]md", args.path):
        raise ValueError("not a documentation destination")
    identity = (args.issue, args.uuid, args.team, args.project, args.label)
    previous = linear_destination.read(*identity)
    if previous["state"] not in ("In Review", "Done") or previous["assigneeId"] is not None:
        raise RuntimeError("unexpected state or owner")
    merge = github_destination.verify(args.repo, args.branch, args.base, args.head, args.path)
    if args.accepted_merge is not None:
        if not re.fullmatch("[a-f0-9]{40}", merge) or merge != args.accepted_merge:
            raise RuntimeError("destination does not match release-owner acceptance")
        if previous["state"] != "Done":
            previous = linear_destination.settle(*identity, previous)
            if previous["state"] != "Done":
                raise RuntimeError("settlement unknown")
    return {"issue": args.issue, "head": args.head, "merge": merge,
            "state": previous["state"], "read_only": args.accepted_merge is None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for field in ("issue", "uuid", "team", "project", "label", "repo", "branch", "base", "head", "path"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--accepted-merge", help="Permit settlement only for this accepted merge SHA")
    print(json.dumps(handoff(parser.parse_args())))
