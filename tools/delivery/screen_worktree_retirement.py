"""Report-only retirement screening for a trusted Git worktree registry."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess


def git(repo, *args, check=True):
    return subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
         "-c", "protocol.allow=never", "-C", str(repo), *args],
        capture_output=True, timeout=15, check=check
    )


def path_of(raw):
    return Path(os.fsdecode(raw)).resolve()


def parse_registry(raw):
    rows = []
    row = {}
    for field in raw.split(b"\0"):
        if not field:
            if row:
                rows.append(row)
                row = {}
            continue
        key, _, val = field.partition(b" ")
        row[key.decode("ascii")] = os.fsdecode(val)
    if row:
        rows.append(row)
    if not rows or any("worktree" not in row for row in rows):
        raise ValueError("invalid worktree registry")
    return rows


def index_guards(repo):
    """Fail closed for worktrees where porcelain can omit tracked state."""
    reasons = []
    tags = {entry[:1] for entry in git(repo, "ls-files", "-v", "-z").stdout.split(b"\0") if entry}
    if any(tag.islower() for tag in tags):
        reasons.append("assume-unchanged-index-entry")
    if tags.intersection((b"S", b"s")):
        reasons.append("skip-worktree-index-entry")
    entries = git(repo, "ls-files", "--stage", "--sparse", "-z").stdout.split(b"\0")
    if any(e.startswith(b"160000 ") for e in entries):
        reasons.append("submodule-or-gitlink-ownership-unverified")
    sparse = any(e.startswith(b"040000 ") for e in entries)
    for key in ("core.sparseCheckout", "index.sparse"):
        setting = git(repo, "config", "--bool", "--get", key, check=False)
        if setting.returncode not in (0, 1):
            raise ValueError("index configuration unavailable")
        sparse |= setting.stdout.strip() == b"true"
    if sparse:
        reasons.append("sparse-checkout-or-index")
    return reasons


def screen(repo, placement, accepted, protected_paths=(), live_refs=()):
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", accepted):
        raise ValueError("accepted must be a full Git commit object ID")
    if git(repo, "rev-parse", accepted + "^{commit}").stdout.strip().decode() != accepted:
        raise ValueError("accepted identity does not resolve to the exact commit")
    common = path_of(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.rstrip(b"\n"))
    rows = parse_registry(git(repo, "worktree", "list", "--porcelain", "-z").stdout)
    protected = tuple(p.resolve() for p in protected_paths)
    refnames = tuple(live_refs)
    if any(not x.startswith("refs/") or not git(repo, "check-ref-format", x, check=False).returncode == 0 for x in refnames):
        raise ValueError("live refs must be full valid ref names")
    tips = {git(repo, "rev-parse", "--verify", x + "^{commit}").stdout.strip().decode()
            for x in refnames}
    refs = set(refnames)
    expected_objects = common / "objects"
    effective_objects = Path(os.fsdecode(git(
        repo, "rev-parse", "--path-format=absolute", "--git-path", "objects"
    ).stdout.rstrip(b"\0\r\n")))
    object_redirected = ("GIT_OBJECT_DIRECTORY" in os.environ
                         or effective_objects != expected_objects
                         or effective_objects.resolve() != expected_objects)
    has_alternates = (os.path.lexists(effective_objects / "info/alternates")
                      or bool(os.getenv("GIT_ALTERNATE_OBJECT_DIRECTORIES")))
    placement = placement.resolve()
    result = []
    for row in rows:
        entry = Path(row["worktree"])
        p = entry.resolve()
        head = row.get("HEAD")
        reasons = []
        if p == common.parent or "bare" in row or p == Path(rows[0]["worktree"]).resolve():
            reasons.append("canonical")
        if any(p == x or p.is_relative_to(x) or x.is_relative_to(p) for x in protected):
            reasons.append("shared-or-explicit-protected-path")
        if row.get("branch") in refs or head in tips:
            reasons.append("live-ref")
        if "locked" in row:
            reasons.append("registry-locked")
        if entry.is_symlink() or entry != p or p == placement or not p.is_relative_to(placement):
            reasons.append("not-in-verified-placement")
        if not p.is_dir() or "prunable" in row:
            reasons.append("missing-or-prunable")
        if has_alternates:
            reasons.append("shared-alternate-object-store")
        if object_redirected:
            reasons.append("noncanonical-or-redirected-object-store")
        if not reasons:
            try:
                observed = path_of(git(p, "rev-parse", "--path-format=absolute",
                                       "--git-common-dir").stdout.rstrip(b"\n"))
                if observed != common:
                    reasons.append("shared-or-foreign-git-store")
                else:
                    private = path_of(git(p, "rev-parse", "--absolute-git-dir").stdout.rstrip(b"\n"))
                    linked_root = common / "worktrees"
                    backlink = private / "gitdir"
                    if (private.parent != linked_root or backlink.is_symlink()
                            or not backlink.is_file()
                            or path_of(backlink.read_bytes().rstrip(b"\n")) != p / ".git"):
                        reasons.append("linked-private-metadata-unverified")
                if git(p, "rev-parse", "--verify", "HEAD").stdout.strip().decode() != head:
                    reasons.append("worktree-changed-during-observation")
                guards = index_guards(p)
                reasons.extend(guards)
                # Never traverse a detected gitlink to decide another checkout's custody.
                mode = ("all" if "submodule-or-gitlink-ownership-unverified" in guards
                        else "none")
                status = git(p, "status", "--porcelain=v1", "-z", "--untracked-files=all",
                             "--ignored=matching", "--ignore-submodules=" + mode).stdout
                for item in status.split(b"\0"):
                    if item.startswith(b"!! "):
                        if "ignored-evidence" not in reasons:
                            reasons.append("ignored-evidence")
                    elif item and "dirty-or-untracked" not in reasons:
                        reasons.append("dirty-or-untracked")
                contains = git(repo, "merge-base", "--is-ancestor", head, accepted, check=False)
                if contains.returncode == 1:
                    reasons.append("not-in-accepted-ancestry")
                    refs_for_head = git(repo, "for-each-ref", "--format=%(refname)",
                                        "--contains", head, "refs/heads", "refs/tags").stdout.strip()
                    if not refs_for_head:
                        reasons.append("sole-unpublished-object-risk")
                elif contains.returncode != 0:
                    reasons.append("source-comparison-unavailable")
            except (OSError, ValueError, TypeError, subprocess.SubprocessError):
                reasons.append("observation-failed")
        result.append({
            "worktree": str(p), "commit": head, "branch": row.get("branch"),
            "finding": "hold" if reasons else "candidate-for-independent-review",
            "reasons": reasons, "retirement_authorized": False,
        })
    return {"accepted_commit": accepted, "mode": "dry-run",
            "host_references_verified": False, "observations": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--placement", type=Path, required=True)
    parser.add_argument("--accepted-commit", required=True)
    parser.add_argument("--shared-path", type=Path, action="append", default=[])
    parser.add_argument("--live-ref", action="append", default=[])
    args = parser.parse_args()
    try:
        result = screen(args.repo, args.placement, args.accepted_commit,
                        args.shared_path, args.live_ref)
    except (OSError, ValueError, subprocess.SubprocessError):
        print(json.dumps({"mode": "dry-run", "finding": "blocked",
                          "retirement_authorized": False}))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
