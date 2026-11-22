"""Offline source and release-artifact identity check. Never installs or invokes artifacts."""
import argparse
import hashlib
import json
import os
import stat
from pathlib import Path, PurePosixPath
import re
import subprocess
from urllib.parse import urlsplit

OID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
SHA = re.compile(r"[0-9a-f]{64}")
SCHEMA = "uif.release-artifact-provenance/1"


def _valid(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _g(repo, *args):
    return subprocess.run(
        ["git", "-c", "protocol.allow=never", "-C", str(repo), *args],
        capture_output=True, check=True, timeout=10
    ).stdout.strip().decode("ascii")


def _digest_file(artifact_root, name):
    p = PurePosixPath(name)
    if p.is_absolute() or not p.parts or p.as_posix() != name or ".." in p.parts:
        raise ValueError("artifact path is not canonical and contained")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(artifact_root, flags | os.O_DIRECTORY)
    try:
        for part in p.parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        leaf = os.open(p.parts[-1], flags, dir_fd=fd)
        try:
            if not stat.S_ISREG(os.fstat(leaf).st_mode):
                raise ValueError("artifact is not a regular file")
            with os.fdopen(os.dup(leaf), "rb") as f:
                return hashlib.file_digest(f, "sha256").hexdigest()
        finally:
            os.close(leaf)
    finally:
        os.close(fd)


def verify(repo, checkout_commit, checkout_tree, expected_artifact_name, artifact_root, evidence):
    errors = []
    if not _valid(OID, checkout_commit) or not _valid(OID, checkout_tree):
        errors.append("expected source commit and tree must be exact object IDs")
    else:
        try:
            if _g(repo, "rev-parse", "HEAD^{commit}") != checkout_commit:
                errors.append("checkout commit mismatch")
            if _g(repo, "rev-parse", "HEAD^{tree}") != checkout_tree:
                errors.append("checkout tree mismatch")
        except (OSError, ValueError, subprocess.SubprocessError):
            errors.append("local source identity is unavailable")
    if not isinstance(evidence, dict) or evidence.get("schema") != SCHEMA:
        errors.append("missing or unsupported provenance schema")
        evidence = {}
    if evidence.get("source_commit") != checkout_commit or evidence.get("source_tree") != checkout_tree:
        errors.append("release provenance is not bound to the expected source")
    art = evidence.get("artifact")
    if not isinstance(art, dict):
        art = {}
    if not expected_artifact_name or art.get("name") != expected_artifact_name:
        errors.append("external artifact identity is missing or mismatched")
    for k in ("supplier", "version"):
        if not isinstance(art.get(k), str) or not art[k].strip():
            errors.append("external artifact " + k + " is missing")
    loc = art.get("provenance_reference")
    try:
        ref = loc if isinstance(loc, str) else ""
        uri = urlsplit(ref)
        port = uri.port  # Reject malformed and out-of-range ports before using the authority.
        if (uri.scheme != "https" or not uri.hostname or uri.username is not None
                or uri.password is not None or uri.netloc.endswith(":") or port == 0
                or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in ref)
                or uri.query or uri.fragment or not uri.path.strip("/")):
            errors.append("credential-free external artifact provenance reference is required")
    except ValueError:
        errors.append("external artifact provenance reference is invalid")
    expected = art.get("sha256")
    if not _valid(SHA, expected):
        errors.append("an exact external artifact SHA-256 is required")
    elif art.get("name") == expected_artifact_name:
        try:
            if _digest_file(artifact_root, expected_artifact_name) != expected:
                errors.append("external artifact SHA-256 mismatch")
        except (ValueError, OSError):
            errors.append("external artifact not readable as a contained, non-symlink file")
    return {
        "status": "identity-matched" if not errors else "blocked",
        "errors": errors,
        "provenance_authenticity_verified": False,
        "rebuild_or_install_verified": False,
        "deployment_authorized": False,
    }


def _strict_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate provenance field")
        obj[key] = value
    return obj


def _reject_nonstandard_constant(_token):
    raise ValueError("nonstandard JSON number constant")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--tree", required=True)
    ap.add_argument("--artifact-name", required=True)
    ap.add_argument("--artifact-root", type=Path, required=True)
    ap.add_argument("--evidence", type=Path, required=True)
    a = ap.parse_args()
    try:
        evidence = json.loads(a.evidence.read_text(encoding="utf-8"),
                              object_pairs_hook=_strict_object,
                              parse_constant=_reject_nonstandard_constant)
    except (OSError, ValueError):
        evidence = None
    result = verify(a.repo, a.commit, a.tree, a.artifact_name, a.artifact_root, evidence)
    print(json.dumps(result, sort_keys=True))
    return int(result["status"] != "identity-matched")


if __name__ == "__main__":
    raise SystemExit(main())
