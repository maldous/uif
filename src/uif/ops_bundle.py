"""Verify the optional offline operations bundle before loading it."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import stat
import sys
from pathlib import Path

MANIFEST = "manifest.json"
PLATFORM = "linux-x86_64-cp312-glibc234"
PAYLOAD = frozenset({"site-packages", "assets"})
MAX_MANIFEST = 2 * 1024 * 1024
MAX_FILE = 32 * 1024 * 1024
MAX_BUNDLE = 128 * 1024 * 1024
MAX_FILES = 10000
_REVISION = re.compile(r"[0-9a-f]{40}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def check_platform() -> None:
    libc, version = platform.libc_ver()
    glibc = re.fullmatch(r"(\d+)\.(\d+)(?:\.\d+)?", version)
    if (
        sys.platform != "linux"
        or platform.machine() != "x86_64"
        or sys.implementation.name != "cpython"
        or sys.version_info[:2] != (3, 12)
        or libc != "glibc"
        or not glibc
        or tuple(map(int, glibc.groups())) < (2, 34)
    ):
        raise ValueError("unsupported operations bundle platform")


def manifest_bytes(revision: str, files: dict) -> bytes:
    return (
        json.dumps(
            {
                "schema": 1,
                "platform": PLATFORM,
                "revision": revision,
                "files": files,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode()


def _parts(name: str) -> list[str]:
    parts = name.split("/")
    if (
        not 2 <= len(parts) <= 32
        or parts[0] not in PAYLOAD
        or any(part in {"", ".", ".."} for part in parts)
        or len(name) > 1024
        or any(
            not char.isascii() or not char.isprintable() or char == "\\"
            for char in name
        )
    ):
        raise ValueError("invalid operations bundle path")
    return parts


def parse_manifest(data: bytes, revision: str, digest: str) -> dict:
    if (
        len(data) > MAX_MANIFEST
        or not _REVISION.fullmatch(revision)
        or not _DIGEST.fullmatch(digest)
        or hashlib.sha256(data).hexdigest() != digest
    ):
        raise ValueError("operations bundle manifest digest or binding mismatch")
    try:
        manifest = json.loads(data)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError("invalid operations bundle manifest") from exc
    if (
        not isinstance(manifest, dict)
        or set(manifest) != {"schema", "platform", "revision", "files"}
        or type(manifest["schema"]) is not int
        or manifest["schema"] != 1
        or manifest["platform"] != PLATFORM
        or manifest["revision"] != revision
        or not isinstance(manifest["files"], dict)
    ):
        raise ValueError("invalid operations bundle manifest")
    files = manifest["files"]
    if len(files) > MAX_FILES or "assets/index.html" not in files:
        raise ValueError("invalid operations bundle inventory")
    total = 0
    roots: set[str] = set()
    for name, info in files.items():
        roots.add(_parts(name)[0])
        if (
            not isinstance(info, dict)
            or set(info) != {"sha256", "size"}
            or not isinstance(info["sha256"], str)
            or not _DIGEST.fullmatch(info["sha256"])
            or type(info["size"]) is not int
            or not 0 <= info["size"] <= MAX_FILE
        ):
            raise ValueError("invalid operations bundle file metadata")
        total += info["size"]
    if (
        roots != PAYLOAD
        or total > MAX_BUNDLE
        or manifest_bytes(revision, files) != data
    ):
        raise ValueError("invalid operations bundle inventory")
    return files


def _private(fd: int, *, directory: bool) -> os.stat_result:
    info = os.fstat(fd)
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        info.st_uid != os.getuid()
        or info.st_mode & 0o7077
        or not expected(info.st_mode)
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError(
            "operations bundle requires owner-only regular files and directories"
        )
    return info


def _verify_dir(fd: int, prefix: str, files: dict, directories: set[str]) -> None:
    _private(fd, directory=True)
    for name in os.listdir(fd):
        relative = prefix + name
        if relative in directories:
            child = os.open(name, _DIRECTORY, dir_fd=fd)
            try:
                directories.remove(relative)
                _verify_dir(child, relative + "/", files, directories)
            finally:
                os.close(child)
        elif relative in files:
            with os.fdopen(os.open(name, _FILE, dir_fd=fd), "rb") as content:
                info = _private(content.fileno(), directory=False)
                expected = files.pop(relative)
                if (
                    info.st_size != expected["size"]
                    or hashlib.file_digest(content, "sha256").hexdigest()
                    != expected["sha256"]
                ):
                    raise ValueError("operations bundle content mismatch")
        elif relative != MANIFEST:
            raise ValueError("unexpected operations bundle entry")


def verify(directory: Path, revision: str, digest: str) -> tuple[Path, Path]:
    """Return verified library and asset paths without changing import state."""
    check_platform()
    directory = Path(directory).absolute()
    try:
        if directory != directory.resolve(strict=True):
            raise ValueError("operations bundle requires a canonical directory")
        fd = os.open(directory, _DIRECTORY)
        try:
            _private(fd, directory=True)
            with os.fdopen(os.open(MANIFEST, _FILE, dir_fd=fd), "rb") as manifest:
                _private(manifest.fileno(), directory=False)
                files = parse_manifest(
                    manifest.read(MAX_MANIFEST + 1), revision, digest
                )
            directories = set()
            for name in files:
                parts = _parts(name)
                directories.update("/".join(parts[:i]) for i in range(1, len(parts)))
            if directories.intersection(files):
                raise ValueError("conflicting operations bundle paths")
            _verify_dir(fd, "", files, directories)
            if files or directories:
                raise ValueError("incomplete operations bundle")
        finally:
            os.close(fd)
    except (OSError, RuntimeError) as exc:
        raise ValueError("operations bundle cannot be verified") from exc
    return directory / "site-packages", directory / "assets"
