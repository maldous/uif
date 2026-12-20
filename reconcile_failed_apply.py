"""Quarantine the unselected failed normal-stage material without selecting it.

This is an intentionally one-purpose, root-only recovery helper.  It is not an
installer, does not write the selector/drop-in, and has no service or network
operation.  Its only mutation is a same-filesystem rename into root-only
custody after proving the known failed original is still wholly unselected.
"""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys


FAILED_OPERATION = "8239060de73f1fc6db0420831844787070e9505276544cd8ad80852eb5f5900e"
FAILED_ORIGINAL_SHA256 = "496b1287055068928e20629d4e269bf2585fa6c514d2bb3bbfafff5eee70c046"
STAGE_RECEIPT_SHA256 = "e1720c83208726c89d447ef16bf0e2a0973ea9d145747c91ed1dcdb03f58db08"
SELECTOR_SHA256 = "ad3b59d7d8b0674ac091dd12119456ab2ef7e79e9f42d77dcd3e9cf4a8339616"
DROPIN_SHA256 = "a1030b1010bc467e3151515498bc456349d8eec688173e1140f765403788eab8"

UPGRADE_ROOT = Path("/var/lib/uif-stokowski/idle-upgrade/normal-upgrades-v1") / FAILED_OPERATION
SELECTOR = Path("/var/lib/uif-stokowski/commissioned-normal/selection.json")
DROPIN = Path("/etc/systemd/system/stokowski-foo.service.d/90-uif-commissioned-normal.conf")
CURRENT_STAGE = Path("/opt/uif-stokowski/uif1313-normal-uif1348-dfc5e8ba")
FAILED_STAGE = Path("/opt/uif-stokowski/uif1313-normal-uif1348-6ea95720")
CUSTODY_ROOT = Path("/opt/uif-stokowski/failed-normal-stage-custody") / FAILED_OPERATION
QUARANTINED_STAGE = CUSTODY_ROOT / FAILED_STAGE.name
CACHE_ROOT = CUSTODY_ROOT / "empty-pycache"
RECEIPT = UPGRADE_ROOT / "failed-apply-reconciliation.json"
STAGE_RECEIPT = ".uif-normal-stage-original.json"
CACHE_DIRS = (
    Path("venv/lib/python3.12/site-packages/uif/__pycache__"),
    Path("venv/lib/python3.12/site-packages/uif/stokowski_cloudflare/__pycache__"),
)
NO_SELECTION_ARTIFACTS = (
    "cutover-installer.json",
    "candidate-selection-intent.json",
    "candidate-selection-receipt.json",
)


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def canonical(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def exact_file(path: Path, expected: str, mode: int) -> bytes:
    info = path.lstat()
    assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not path.is_symlink(), path
    assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (0, 0, mode), path
    raw = path.read_bytes()
    assert digest(raw) == expected, path
    return raw


def root_directory(path: Path, mode: int) -> None:
    try:
        path.mkdir(mode=mode)
    except FileExistsError:
        pass
    info = path.lstat()
    assert stat.S_ISDIR(info.st_mode) and not path.is_symlink(), path
    assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (0, 0, mode), path


def protected_child(root: Path, relative_parent: Path) -> Path:
    """Build only root-only 0700 custody parents, component by component."""
    parent = root
    for component in relative_parent.parts:
        assert component not in {"", ".", ".."}
        parent /= component
        root_directory(parent, 0o700)
    return parent


def fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def cache_members(path: Path) -> dict[str, str]:
    """Allow only empty caches or CPython 3.12 bytecode, preserving it intact."""
    info = path.lstat()
    assert stat.S_ISDIR(info.st_mode) and not path.is_symlink(), path
    assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (0, 0, 0o700), path
    members: dict[str, str] = {}
    for member in path.iterdir():
        member_info = member.lstat()
        assert (stat.S_ISREG(member_info.st_mode) and member_info.st_nlink == 1
                and not member.is_symlink()), member
        assert (member_info.st_uid, member_info.st_gid, stat.S_IMODE(member_info.st_mode)) == (0, 0, 0o600), member
        assert member.name.endswith(".cpython-312.pyc"), member
        members[member.name] = digest(member.read_bytes())
    assert len(members) == len(set(members))
    return dict(sorted(members.items()))


def stage_before_cache_extraction(path: Path) -> dict[str, object]:
    info = path.lstat()
    assert stat.S_ISDIR(info.st_mode) and not path.is_symlink(), path
    assert (info.st_uid, info.st_gid) == (0, 0), path
    receipt = exact_file(path / STAGE_RECEIPT, STAGE_RECEIPT_SHA256, 0o400)
    return {"stage_receipt_sha256": digest(receipt),
            "cache_members": {str(relative): cache_members(path / relative) for relative in CACHE_DIRS}}


def stage_after_cache_extraction(path: Path) -> None:
    info = path.lstat()
    assert stat.S_ISDIR(info.st_mode) and not path.is_symlink(), path
    assert (info.st_uid, info.st_gid) == (0, 0), path
    exact_file(path / STAGE_RECEIPT, STAGE_RECEIPT_SHA256, 0o400)
    for relative in CACHE_DIRS:
        assert not os.path.lexists(path / relative), path / relative


def same_filesystem(source: Path, destination_parent: Path) -> None:
    assert source.lstat().st_dev == destination_parent.lstat().st_dev, (source, destination_parent)


def move_once(source: Path, destination: Path, verifier) -> None:
    """Rename once; a resumed execution accepts only the exact destination."""
    if os.path.lexists(source):
        assert not os.path.lexists(destination), destination
        verifier(source)
        same_filesystem(source, destination.parent)
        os.rename(source, destination)
        fsync_directory(source.parent)
        fsync_directory(destination.parent)
    else:
        assert os.path.lexists(destination), source
    verifier(destination)


def preserve_receipt(raw: bytes) -> None:
    try:
        descriptor = os.open(RECEIPT, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o400)
    except FileExistsError:
        assert exact_file(RECEIPT, digest(raw), 0o400) == raw
        return
    with os.fdopen(descriptor, "wb") as stream:
        os.fchmod(stream.fileno(), 0o400)
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    fsync_directory(RECEIPT.parent)


def main() -> None:
    assert os.getresuid() == (0, 0, 0) and not sys.argv[1:]
    for name in NO_SELECTION_ARTIFACTS:
        assert not os.path.lexists(UPGRADE_ROOT / name), UPGRADE_ROOT / name
    exact_file(UPGRADE_ROOT / "upgrade-original.json", FAILED_ORIGINAL_SHA256, 0o400)
    selector_before = exact_file(SELECTOR, SELECTOR_SHA256, 0o444)
    dropin_before = exact_file(DROPIN, DROPIN_SHA256, 0o444)
    selected = json.loads(selector_before)
    assert selected.get("stage") == str(CURRENT_STAGE) and selected.get("stage") != str(FAILED_STAGE)
    if os.path.lexists(FAILED_STAGE):
        preimage = stage_before_cache_extraction(FAILED_STAGE)
    elif os.path.lexists(QUARANTINED_STAGE / CACHE_DIRS[0]):
        # An earlier execution moved the complete stage but not its caches.
        preimage = stage_before_cache_extraction(QUARANTINED_STAGE)
    else:
        # An earlier execution completed the moves; reconstruct the immutable
        # inventory from its root-only cache custody before accepting resume.
        stage_after_cache_extraction(QUARANTINED_STAGE)
        preimage = {"cache_members": {
            str(relative): cache_members(CACHE_ROOT / relative) for relative in CACHE_DIRS}}

    root_directory(CUSTODY_ROOT.parent, 0o700)
    root_directory(CUSTODY_ROOT, 0o700)
    # Keep the exact receipt and all cache contents with the stage until its
    # protected move succeeds; this makes interruption recovery unambiguous.
    if os.path.lexists(FAILED_STAGE):
        move_once(FAILED_STAGE, QUARANTINED_STAGE, stage_before_cache_extraction)
    else:
        # The full-stage move may already be durable.  Cache extraction below
        # independently resumes from either its pre- or post-extraction form.
        assert os.path.lexists(QUARANTINED_STAGE), QUARANTINED_STAGE
    root_directory(CACHE_ROOT, 0o700)
    for relative in CACHE_DIRS:
        destination = CACHE_ROOT / relative
        protected_child(CACHE_ROOT, relative.parent)
        move_once(QUARANTINED_STAGE / relative, destination, cache_members)
    stage_after_cache_extraction(QUARANTINED_STAGE)
    assert exact_file(SELECTOR, SELECTOR_SHA256, 0o444) == selector_before
    assert exact_file(DROPIN, DROPIN_SHA256, 0o444) == dropin_before

    evidence = canonical({
        "schema": "uif.failed-normal-stage-reconciliation/1",
        "failed_operation": FAILED_OPERATION,
        "failed_original_sha256": FAILED_ORIGINAL_SHA256,
        "stage_receipt_sha256": STAGE_RECEIPT_SHA256,
        "selector_sha256": SELECTOR_SHA256,
        "dropin_sha256": DROPIN_SHA256,
        "unselected_current_stage": str(CURRENT_STAGE),
        "quarantined_stage": str(QUARANTINED_STAGE),
        "cache_custody": str(CACHE_ROOT),
        "cache_members": preimage["cache_members"],
        "status": "failed_stage_quarantined_not_selected",
    })
    preserve_receipt(evidence)
    print(json.dumps({"status": "failed_stage_quarantined_not_selected",
                      "receipt_sha256": digest(evidence), "stage": str(QUARANTINED_STAGE)}, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
