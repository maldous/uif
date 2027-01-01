"""Check Morgan's selected guidance or granted Git objects without installing anything."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SKILL = Path(".agents/skills/uif-morgan-operations/SKILL.md")
sys.path.insert(0, str(ROOT / "src"))
from uif.ops_adapters import ReadGrants
from uif.ops_git import git_revision


def selected_skill(skill):
    expected = ROOT / SKILL
    return (expected.is_file() and expected.resolve(strict=True) == expected
            and skill.resolve(strict=True) == expected)


def guidance(skill, revision):
    """Require the discoverable file to resolve into this exact reviewed checkout."""
    sys.path.insert(0, str(ROOT / "tools/agents"))
    from install_policy_bundle import validate_bundle
    from docs.check_links import check

    policy = validate_bundle(ROOT, revision)
    if not selected_skill(skill) or check(ROOT):
        raise ValueError("Stale skill or incomplete guidance")
    return dict(state="matched", revision=revision, policy=policy)


def git_inputs(directory, revision):
    """Run the existing bounded enumeration through the same positive grant."""
    grants = ReadGrants(directory, git_revision(revision), {"repository": "maldous/uif"})
    config = grants._config()
    revisions = config["git"]["revisions"]
    if (type(revisions) is not list or not revisions or len(set(revisions)) != len(revisions)):
        raise ValueError("Invalid granted revisions")
    unavailable = []
    for head in revisions:
        git_revision(head)
        try:
            result = grants.call("list_files", {"head": head})
            if (result.get("state") != "observed" or result.get("head") != head
                    or not result.get("items")):
                unavailable.append(head)
        except (OSError, ValueError, LookupError, RuntimeError):
            unavailable.append(head)
    if grants._config() != config:
        raise ValueError("Source grant changed")
    return dict(state="unavailable" if unavailable else "matched",
                checked=len(revisions), unavailable=unavailable)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--config", type=Path)
    mode.add_argument("--skill", type=Path)
    args = parser.parse_args()
    try:
        report = (guidance(args.skill, args.revision) if args.skill is not None
                  else git_inputs(args.config, args.revision))
    except (OSError, TypeError, ValueError, LookupError, RuntimeError, subprocess.SubprocessError):
        report = dict(state="unavailable")
    print(json.dumps(report))
    raise SystemExit(int(report["state"] != "matched"))
