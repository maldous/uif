"""Reject concrete tracker bindings in the current tracked worktree."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys

# Generic tracker documentation and placeholder syntax remain permissible.
ISSUE = re.compile(
    r"(?<![A-Za-z0-9])(?P<team>[A-Z]{2,10}[0-9]*)[-_][0-9]+(?![A-Za-z0-9])"
    r"|(?<![A-Za-z0-9])(?P<legacy>(?i:uif|anqr|cix|cq))[-_]?[0-9]+(?![A-Za-z0-9])"
)
# Standard identifiers that use the same spelling as tracker keys.
STANDARD_PREFIXES = {"UTF", "SHA", "ISO", "HTTP", "FIG", "CVE", "RFC"}
UUID = re.compile(
    r"(?i)(?<![0-9a-f])(?:[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
    r"|[0-9a-f]{32})(?![0-9a-f])"
)
TRACKER_URL = re.compile(r"(?i)https?://(?:www\.)?linear\.app/([^/\s?#]+)(?:/[^\s\])>\"']*)?")
CONTEXT = re.compile(r"(?i)linear|(?:workspace|team|project|issue)[_-]?(?:id|uuid|slug|key)")
ASSIGNMENT = re.compile(
    r"""(?ix)\b(?:linear[_-]?(?:workspace|team|project|issue)(?:[_-]?(?:id|uuid|slug|key))?
    |(?:workspace|team|project|issue)[_-]?(?:id|uuid|slug|key))
    ["']?\s*[:=]\s*["']([a-z0-9][a-z0-9_-]{2,})["']"""
)
DOC_HOST_PATHS = {"docs", "developers", "changelog"}


def inspect(text: str, path: str) -> list[str]:
    findings = []
    for number, line in enumerate(text.splitlines(), 1):
        if any((m.group("team") or m.group("legacy")).upper() not in STANDARD_PREFIXES
               for m in ISSUE.finditer(line)):
            findings.append(f"{path}:{number}: concrete issue key")
        for match in TRACKER_URL.finditer(line):
            if match.group(1).lower() not in DOC_HOST_PATHS:
                findings.append(f"{path}:{number}: workspace-specific Linear URL")
        if UUID.search(line):
            findings.append(f"{path}:{number}: literal UUID")
        if CONTEXT.search(line) and ASSIGNMENT.search(line):
            findings.append(f"{path}:{number}: literal tracker binding")
    return findings


def check(root: Path) -> list[str]:
    raw = subprocess.check_output(["git", "ls-files", "--cached", "-z"], cwd=root)
    findings = []
    for name in raw.split(b"\0"):
        if not name:
            continue
        relative = os.fsdecode(name)
        findings.extend(inspect(relative, relative))
        path = root / relative
        if path.is_symlink():
            findings.extend(inspect(os.readlink(path), relative))
            continue
        if not path.is_file():  # A deletion in the working tree has no current content.
            continue
        data = path.read_bytes()
        if b"\0" not in data:
            findings.extend(inspect(data.decode("utf-8", errors="replace"), relative))
    return findings


if __name__ == "__main__":
    try:
        errors = check(Path(__file__).resolve().parents[1])
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Cannot inspect tracked files: {exc}", file=sys.stderr)
        sys.exit(2)
    for error in errors:
        print(error, file=sys.stderr)
    sys.exit(bool(errors))
