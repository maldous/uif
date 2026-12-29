"""Build or install the optional operations sidecar for a UIF zip release."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from uif import ops_bundle

LOCK = Path(__file__).with_name("requirements-linux-x86_64-cp312.lock")
_ASSET = re.compile(
    r"[A-Za-z0-9_.-]+-[A-Za-z0-9_-]{8,}\."
    r"(?:js|css|svg|png|jpe?g|webp|avif|gif|ico|woff2?|ttf|otf)"
)
_PRIVATE_MARKER = b'name="uif-operations-private"'


def _destination(path: Path) -> Path:
    path = path.absolute()
    parent = path.parent
    info = parent.lstat()
    if (
        parent != parent.resolve(strict=True)
        or not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise ValueError("destination requires an existing owner-only parent directory")
    if os.path.lexists(path):
        raise FileExistsError("operations bundle destination already exists")
    return path


def _record(path: Path) -> dict:
    with path.open("rb") as data:
        size = os.fstat(data.fileno()).st_size
        if size > ops_bundle.MAX_FILE:
            raise ValueError("operations bundle file is too large")
        return {"sha256": hashlib.file_digest(data, "sha256").hexdigest(), "size": size}


def _assets(source: Path, target: Path) -> None:
    entries = sorted(source.iterdir())
    if {entry.name for entry in entries} != {"assets", "index.html"}:
        raise ValueError("expected the private Vite distribution layout")
    index = source / "index.html"
    files = source / "assets"
    if (
        source.is_symlink()
        or index.is_symlink()
        or not index.is_file()
        or files.is_symlink()
        or not files.is_dir()
    ):
        raise ValueError("unexpected private asset type")
    html = _record(index)
    if not html["size"] or _PRIVATE_MARKER not in index.read_bytes():
        raise ValueError("the private Vite build marker is missing")
    entries = sorted(files.iterdir())
    if not entries:
        raise ValueError("compiled private assets are missing")
    target.mkdir(mode=0o700)
    (target / "assets").mkdir(mode=0o700)
    shutil.copyfile(index, target / index.name)
    for entry in entries:
        if (
            not _ASSET.fullmatch(entry.name)
            or not entry.is_file()
            or entry.is_symlink()
            or entry.stat().st_size > ops_bundle.MAX_FILE
        ):
            raise ValueError("unexpected private asset")
        shutil.copyfile(entry, target / "assets" / entry.name)


def _dependencies(wheelhouse: Path, target: Path) -> None:
    if not wheelhouse.is_dir() or wheelhouse.is_symlink():
        raise ValueError("a local wheelhouse directory is required")
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "pip",
            "--disable-pip-version-check",
            "--no-cache-dir",
            "install",
            "--no-index",
            "--find-links",
            wheelhouse.resolve().as_uri(),
            "--only-binary=:all:",
            "--require-hashes",
            "--no-compile",
            "--ignore-installed",
            "--no-warn-conflicts",
            "--target",
            str(target),
            "-r",
            str(LOCK),
        ],
        env={"PATH": os.defpath, "PIP_CONFIG_FILE": os.devnull},
        check=True,
        stdout=sys.stderr,
        timeout=180,
    )
    # Console launchers target the preparation interpreter. The sidecar
    # provides importable libraries and UIF uses its own Python entrypoints.
    scripts = target / "bin"
    if scripts.is_dir():
        shutil.rmtree(scripts)


def _archive(destination: Path, bundle: Path, files: dict) -> None:
    with zipfile.ZipFile(destination, mode="x") as zipped:
        for name in sorted([ops_bundle.MANIFEST, *files]):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o400) << 16
            with (bundle / name).open("rb") as source, zipped.open(info, "w") as output:
                shutil.copyfileobj(source, output)
    destination.chmod(0o600)


def build(destination: Path, revision: str, assets: Path, wheelhouse: Path) -> str:
    ops_bundle.check_platform()
    destination = _destination(destination)
    with TemporaryDirectory(prefix=".ops-build-", dir=destination.parent) as tmp:
        tmp = Path(tmp)
        bundle = tmp / "bundle"
        bundle.mkdir(mode=0o700)
        _assets(assets, bundle / "assets")
        _dependencies(wheelhouse, bundle / "site-packages")
        files = {}
        for path in sorted(bundle.rglob("*")):
            if path.is_symlink():
                raise ValueError("unexpected link in prepared bundle")
            if path.is_dir():
                path.chmod(0o700)
                continue
            if not path.is_file():
                raise ValueError("unexpected type in prepared bundle")
            path.chmod(0o400)
            files[path.relative_to(bundle).as_posix()] = _record(path)
        data = ops_bundle.manifest_bytes(revision, files)
        manifest = bundle / ops_bundle.MANIFEST
        manifest.write_bytes(data)
        manifest.chmod(0o400)
        digest = hashlib.sha256(data).hexdigest()
        ops_bundle.verify(bundle, revision, digest)
        archive = tmp / "bundle.zip"
        _archive(archive, bundle, files)
        if archive.stat().st_size > ops_bundle.MAX_BUNDLE + ops_bundle.MAX_MANIFEST:
            raise ValueError("operations archive exceeds size limit")
        os.link(archive, destination)
    return digest


def _archive_entries(zipped: zipfile.ZipFile) -> dict:
    entries = zipped.infolist()
    result = {entry.filename: entry for entry in entries}
    if (
        len(result) != len(entries)
        or len(result) > ops_bundle.MAX_FILES + 1
        or any(
            entry.orig_filename != entry.filename
            or entry.compress_type != zipfile.ZIP_STORED
            or entry.compress_size != entry.file_size
            or (entry.external_attr >> 16) != (stat.S_IFREG | 0o400)
            or entry.flag_bits & 1
            for entry in entries
        )
    ):
        raise ValueError("invalid operations archive entries")
    return result


def install(archive: Path, destination: Path, revision: str, digest: str) -> None:
    ops_bundle.check_platform()
    destination = _destination(destination)
    with (
        os.fdopen(
            os.open(archive, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as raw,
        TemporaryDirectory(prefix=".ops-install-", dir=destination.parent) as tmp,
    ):
        info = os.fstat(raw.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or info.st_mode & 0o7077
            or info.st_size > ops_bundle.MAX_BUNDLE + ops_bundle.MAX_MANIFEST
        ):
            raise ValueError("expected an owner-only operations archive")
        bundle = Path(tmp) / "bundle"
        bundle.mkdir(mode=0o700)
        with zipfile.ZipFile(raw) as zipped:
            entries = _archive_entries(zipped)
            manifest = entries.pop(ops_bundle.MANIFEST, None)
            if manifest is None or manifest.file_size > ops_bundle.MAX_MANIFEST:
                raise ValueError("operations archive manifest is missing or too large")
            data = zipped.read(manifest)
            files = ops_bundle.parse_manifest(data, revision, digest)
            if entries.keys() != files.keys():
                raise ValueError("operations archive inventory differs from manifest")
            for name, info in files.items():
                if entries[name].file_size != info["size"]:
                    raise ValueError("operations archive file size mismatch")
                *parents, basename = name.split("/")
                directory = bundle
                for component in parents:
                    directory /= component
                    directory.mkdir(mode=0o700, exist_ok=True)
                target = directory / basename
                with zipped.open(entries[name]) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                target.chmod(0o400)
        manifest = bundle / ops_bundle.MANIFEST
        manifest.write_bytes(data)
        manifest.chmod(0o400)
        ops_bundle.verify(bundle, revision, digest)
        # The owner-only parent serializes custody. A nonempty installed
        # release is never replaced, even if another installation raced.
        bundle.rename(_destination(destination))


def _verify_source(revision: str) -> None:
    def git(*args):
        return subprocess.check_output(
            [
                "/usr/bin/git",
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                *args,
            ],
            cwd=ROOT,
            env={
                "PATH": os.defpath,
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_NO_REPLACE_OBJECTS": "1",
            },
            timeout=60,
        )

    if (
        ROOT.stat().st_uid != os.getuid()
        or git("rev-parse", "HEAD").decode().strip() != revision
        or git("status", "--porcelain")
    ):
        raise ValueError(
            "expected a clean owner checkout at the selected full revision"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    builder = commands.add_parser("build")
    builder.add_argument("destination", type=Path)
    builder.add_argument("revision")
    builder.add_argument("assets", type=Path)
    builder.add_argument("wheelhouse", type=Path)
    installer = commands.add_parser("install")
    installer.add_argument("archive", type=Path)
    installer.add_argument("destination", type=Path)
    installer.add_argument("revision")
    installer.add_argument("digest")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.command == "build":
            _verify_source(args.revision)
            digest = build(
                args.destination, args.revision, args.assets, args.wheelhouse
            )
        else:
            install(args.archive, args.destination, args.revision, args.digest)
            digest = args.digest
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Operations bundle failed: {exc}\n")
    print(json.dumps({"revision": args.revision, "manifest_sha256": digest}))


if __name__ == "__main__":
    main()
