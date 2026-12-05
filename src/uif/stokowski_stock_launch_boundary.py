"""Pin the launch directory of the separately enrolled Foo writer App Server."""

from pathlib import Path
import re
import stat


_RELEASE_ROOT = Path("/opt/uif-stokowski")
_CWD_NAME = "stock-writer-cwd"
# Codex 0.171.0 requires empty mount targets for this metadata when its
# launch directory is read-only. These are empty directories, never inputs.
_METADATA = (".agents", ".aws", ".codex", ".git")


def stock_writer_launch_directory(release):
    """Use the existing protected release root, with a fixed per-release name."""
    if not isinstance(release, str) or not re.fullmatch(r"uif1359-[a-z0-9-]{1,64}", release):
        raise ValueError("Expected the enrolled UIF-1359 release name")
    return _RELEASE_ROOT / release / _CWD_NAME


def verify_stock_writer_launch_directory(release):
    """Read back only the pinned layout without changing ownership or mode."""
    path = stock_writer_launch_directory(release)
    for ancestor in reversed(path.parents):
        info = ancestor.lstat()
        if not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (0, 0) or info.st_mode & 0o022:
            raise ValueError("Stock writer launch directory has an unprotected ancestor")
    _verify_read_only_directory(path)
    if sorted(entry.name for entry in path.iterdir()) != list(_METADATA):
        raise ValueError("Stock writer launch directory contains unexpected entries")
    for name in _METADATA:
        marker = path / name
        _verify_read_only_directory(marker)
        if any(marker.iterdir()):
            raise ValueError("Stock writer launch metadata must be empty")
    return path


def _verify_read_only_directory(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (0, 0)
            or stat.S_IMODE(info.st_mode) != 0o555):
        raise ValueError("Stock writer launch directory must be root-owned and read-only")


def render_stock_writer_launch_dropin(release):
    """Render only the workdir for the separately pinned private writer unit.

    The existing owner supplies the base unit, credential and tool policy.
    This rendering neither defines nor starts a service.
    """
    return f"[Service]\nWorkingDirectory={stock_writer_launch_directory(release)}\n".encode("ascii")
