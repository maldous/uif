"""Index, verify and locally view owner-held Playwright evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import stat
import struct
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from uif.ops_uat import _binding

INDEX = "uat-index.json"
SCHEMA = "uif-uat-evidence-v1"
TARGET_FIELDS = ("repository", "branch", "revision", "artifact", "deployment")
MAX_INDEX = 64 * 1024
MAX_FILES = 64
MAX_FILE = 128 * 1024 * 1024
MAX_BYTES = 512 * 1024 * 1024
MAX_TRACE = 64 * 1024 * 1024
MAX_TRACE_MEMBERS = 4096
MAX_TRACE_DIRECTORY = 2 * 1024 * 1024
PLAYWRIGHT_VERSION = "1.65.0-alpha-2026-10-30"
SUFFIXES = {
    "report": (".html", ".json", ".xml"),
    "screenshot": (".png", ".jpg", ".jpeg", ".webp"),
    "video": (".webm", ".mp4"),
    "trace": (".zip",),
}
_COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_ZIP_END = struct.Struct("<4s4H2IH")
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def _private(info, *, directory):
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not expected_type(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o7077
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError("Evidence requires owner-only directories and singly linked regular files")


@contextmanager
def _directory(root):
    path = root.absolute()
    if ".." in path.parts:
        raise ValueError("Use a canonical evidence directory")

    with ExitStack() as opened:
        descriptor = os.open(path.anchor, _DIRECTORY)
        opened.callback(os.close, descriptor)
        for part in path.parts[1:]:
            descriptor = os.open(part, _DIRECTORY, dir_fd=descriptor)
            opened.callback(os.close, descriptor)
        _private(os.fstat(descriptor), directory=True)
        yield descriptor


def _parts(name):
    if not isinstance(name, str) or not 1 <= len(name) <= 384:
        raise ValueError("Invalid evidence filename")
    parts = name.split("/")
    if len(parts) > 8 or any(not _COMPONENT.fullmatch(part) for part in parts):
        raise ValueError("Use safe relative Playwright filenames")
    return parts


def _fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _read(root, name, limit, *, copy=None):
    parts = _parts(name)
    with ExitStack() as opened:
        parent = root
        for part in parts[:-1]:
            parent = os.open(part, _DIRECTORY, dir_fd=parent)
            opened.callback(os.close, parent)
            _private(os.fstat(parent), directory=True)

        before = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        _private(before, directory=False)
        content = opened.enter_context(os.fdopen(os.open(parts[-1], _FILE, dir_fd=parent), "rb"))
        initial = os.fstat(content.fileno())
        _private(initial, directory=False)
        if _fingerprint(initial) != _fingerprint(before):
            raise ValueError("Evidence changed while opening")
        size = initial.st_size
        if not 1 <= size <= limit:
            raise ValueError("Evidence exceeds its size bounds or is empty")

        digest = hashlib.sha256()
        remaining = size
        while remaining:
            data = content.read(min(1024 * 1024, remaining))
            if not data:
                raise ValueError("Evidence changed while reading")
            digest.update(data)
            if copy is not None:
                copy.write(data)
            remaining -= len(data)
        final = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        if _fingerprint(final) != _fingerprint(initial):
            raise ValueError("Evidence changed while reading")
        return {"size": size, "sha256": digest.hexdigest()}


def _target(target):
    if not isinstance(target, dict) or set(target) != set(TARGET_FIELDS):
        raise ValueError("An exact repository, branch, revision, artifact and deployment are required")
    return _binding(target)


def _entries(items):
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_FILES:
        raise ValueError("Provide between one and 64 evidence files")
    names = {INDEX.casefold()}
    for kind, name in items:
        _parts(name)
        if kind not in SUFFIXES or not name.lower().endswith(SUFFIXES[kind]) or name.casefold() in names:
            raise ValueError("Evidence kind, extension or filename is invalid or duplicated")
        names.add(name.casefold())


def _limit(kind, total):
    per_file = MAX_TRACE if kind == "trace" else MAX_FILE
    return min(per_file, MAX_BYTES - total)


def _json(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _write_index(root, data):
    name = ".uat-index-" + secrets.token_hex(12)
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=root)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.link(name, INDEX, src_dir_fd=root, dst_dir_fd=root, follow_symlinks=False)
    finally:
        os.unlink(name, dir_fd=root)


def create_index(root, target, items):
    """Return local summary metadata after atomically writing a new private index."""
    target = _target(target)
    _entries(items)
    entries = []
    total = 0
    with _directory(root) as directory:
        for kind, name in sorted(items, key=lambda item: item[1]):
            entry = _read(directory, name, _limit(kind, total))
            entries.append({"kind": kind, "path": name, **entry})
            total += entry["size"]
        data = _json({"schema": SCHEMA, "target": target, "evidence": entries})
        if len(data) > MAX_INDEX:
            raise ValueError("Evidence index exceeds its size bound")
        _write_index(directory, data)
    return _summary(hashlib.sha256(data).hexdigest(), len(entries), total)


def _verify(directory, target, expected):
    target = _target(target)
    if not isinstance(expected, str) or not _DIGEST.fullmatch(expected):
        raise ValueError("Supply the recorded index SHA-256")
    buffer = BytesIO()
    record = _read(directory, INDEX, MAX_INDEX, copy=buffer)
    if record["sha256"] != expected:
        raise ValueError("Evidence index digest mismatch")
    data = buffer.getvalue()
    index = json.loads(data)
    if (
        not isinstance(index, dict)
        or set(index) != {"schema", "target", "evidence"}
        or index["schema"] != SCHEMA
        or _target(index["target"]) != target
        or _json(index) != data
    ):
        raise ValueError("Evidence index format or exact target does not match")
    entries = index["evidence"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_FILES:
        raise ValueError("Invalid evidence index size")
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"kind", "path", "size", "sha256"}
            or not isinstance(entry["kind"], str)
            or type(entry["size"]) is not int
            or not isinstance(entry["sha256"], str)
            or not _DIGEST.fullmatch(entry["sha256"])
        ):
            raise ValueError("Invalid evidence index entry")
    _entries([(entry["kind"], entry["path"]) for entry in entries])
    total = 0
    for entry in entries:
        kind = entry["kind"]
        observed = _read(directory, entry["path"], _limit(kind, total))
        if observed != {"size": entry["size"], "sha256": entry["sha256"]}:
            raise ValueError("Evidence file differs from its indexed bytes")
        total += observed["size"]
    return entries, _summary(expected, len(entries), total)


def _summary(digest, count, total):
    return {"index_sha256": digest, "files": count, "bytes": total}


def verify_index(root, target, expected):
    """Verify against independently retained index hash and bound target."""
    with _directory(root) as directory:
        _, summary = _verify(directory, target, expected)
        return summary


def _check_trace(path):
    # Bound the central directory before ZipFile allocates member records.
    size = path.stat().st_size
    tail_length = min(size, _ZIP_END.size + 65535)
    with path.open("rb") as source:
        source.seek(-tail_length, os.SEEK_END)
        tail = source.read()
    offset = tail.rfind(b"PK\x05\x06")
    if offset < 0 or len(tail) - offset < _ZIP_END.size:
        raise ValueError("Missing trace archive directory")
    _, disk, directory_disk, disk_members, members, length, start, comment = _ZIP_END.unpack_from(tail, offset)
    if (
        disk or directory_disk or disk_members != members
        or not 1 <= members <= MAX_TRACE_MEMBERS
        or length > MAX_TRACE_DIRECTORY
        or start + length != size - tail_length + offset
        or comment != len(tail) - offset - _ZIP_END.size
    ):
        raise ValueError("Trace archive directory exceeds its bounds")
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if (
            len(entries) != members
            or sum(entry.file_size for entry in entries) > MAX_BYTES
            or not any(entry.filename.endswith(".trace") and not entry.is_dir() for entry in entries)
        ):
            raise ValueError("Trace archive is outside the local viewer bounds")


def view_trace(root, target, expected, trace_name, playwright_cli):
    """Give the pinned loopback viewer only one verified trace in an isolated directory."""
    if not playwright_cli.is_absolute() or playwright_cli.name != "cli.js" or not playwright_cli.is_file():
        raise ValueError("Use the absolute cli.js path of the trusted local Playwright installation")
    with _directory(root) as directory:
        entries, _ = _verify(directory, target, expected)
        trace = next((row for row in entries if row["kind"] == "trace" and row["path"] == trace_name), None)
        if trace is None:
            raise ValueError("Choose a trace present in the verified index")
        command = ["node", str(playwright_cli)]
        version = subprocess.run(
            [*command, "--version"], check=True, capture_output=True, text=True, timeout=5,
        ).stdout.strip()
        if version != "Version " + PLAYWRIGHT_VERSION:
            raise ValueError("The local Playwright version does not match the reviewed pin")
        with TemporaryDirectory(prefix=".uat-trace-", dir=root.absolute()) as staging:
            selected = Path(staging) / "trace.zip"
            fd = os.open(selected, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as output:
                observed = _read(directory, trace_name, MAX_TRACE, copy=output)
            if observed != {"size": trace["size"], "sha256": trace["sha256"]}:
                raise ValueError("Trace changed since verification")
            _check_trace(selected)
            subprocess.run(
                [*command, "show-trace", "--host", "127.0.0.1", "--port", "0", str(selected)],
                stdin=subprocess.DEVNULL, check=True,
            )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("index", "verify", "view-trace"):
        sub = commands.add_parser(command)
        sub.add_argument("--root", type=Path, required=True)
        for key in TARGET_FIELDS:
            sub.add_argument("--" + key, required=True)
        if command == "index":
            for kind in SUFFIXES:
                sub.add_argument("--" + kind, action="append", default=[])
        else:
            sub.add_argument("--index-sha256", required=True)
        if command == "view-trace":
            sub.add_argument("--trace", required=True)
            sub.add_argument("--playwright-cli", type=Path, required=True)
    args = parser.parse_args(argv)
    target = {key: getattr(args, key) for key in TARGET_FIELDS}

    try:
        if args.command == "index":
            items = [(kind, name) for kind in SUFFIXES for name in getattr(args, kind)]
            summary = create_index(args.root, target, items)
        elif args.command == "verify":
            summary = verify_index(args.root, target, args.index_sha256)
        else:
            view_trace(args.root, target, args.index_sha256, args.trace, args.playwright_cli)
            return 0
    except KeyboardInterrupt:
        return 130
    except (OSError, json.JSONDecodeError, UnicodeError, RecursionError, BadZipFile, subprocess.SubprocessError):
        print("Unable to read, write or view the local evidence", file=sys.stderr)
        return 1
    except (ValueError, TypeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(_json(summary).decode("ascii"), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
