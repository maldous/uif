"""Create the protected UIF-1374 systemd credential from custodian stdin.

Run the reviewed fixed receiver as the enrolled Foo credential custodian.
The Windmill command runner does not supply its stdin or act as the custodian.
"""

from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile

_DESTINATION = Path("/etc/credstore.encrypted/uif1374-openrouter-api-key.cred")
_NAME = "openrouter-api-key"
_KEY_SHA256 = "925de0af3e40294ddb7b19777e0693cc33af7fcf7b26c5ab9e99eb672a5f255c"
_MAX_KEY_BYTES = 512
_MAX_ENCRYPTED_BYTES = 16384


def provision(source, destination, expected):
    if (
        os.geteuid() != 0 or not isinstance(destination, Path) or not destination.is_absolute()
        or not re.fullmatch(r"[0-9a-f]{64}", expected)
        or destination.parent.resolve(strict=True) != destination.parent
    ):
        raise ValueError("Protected credential receiver deployment is invalid")
    for parent in destination.parents:
        mode = parent.stat()
        if mode.st_uid != 0 or not stat.S_ISDIR(mode.st_mode) or mode.st_mode & 0o022:
            raise ValueError("Protected credential receiver destination is not root-owned")
    if os.path.lexists(destination):
        raise FileExistsError("Original credential destination already exists")
    raw = source.read(_MAX_KEY_BYTES + 1)
    if (
        not 0 < len(raw) <= _MAX_KEY_BYTES or any(byte < 33 or byte > 126 for byte in raw)
        or sha256(raw).hexdigest() != expected
    ):
        raise ValueError("Protected credential does not match the approved identity")

    try:
        process = subprocess.run(
            ("/usr/bin/systemd-creds", "encrypt", f"--name={_NAME}", "-", "-"),
            input=raw, capture_output=True, check=False, timeout=15,
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
        )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("Protected credential encryption failed") from None
    if process.returncode != 0 or not 0 < len(process.stdout) <= _MAX_ENCRYPTED_BYTES:
        raise RuntimeError("Protected credential encryption failed")
    encrypted = process.stdout
    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, delete=False) as file:
            temporary = Path(file.name)
            os.fchmod(file.fileno(), 0o400)
            file.write(encrypted)
            file.flush()
            os.fsync(file.fileno())
        os.link(temporary, destination, follow_symlinks=False)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    directory = os.open(destination.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return sha256(encrypted).hexdigest()


if __name__ == "__main__":
    if not sys.flags.isolated or len(sys.argv) != 1 or sys.stdin.isatty():
        raise SystemExit("Expected the fixed isolated credential receiver and custodian pipe")
    try:
        digest = provision(sys.stdin.buffer, _DESTINATION, _KEY_SHA256)
    except (ValueError, RuntimeError, OSError):
        raise SystemExit("UIF-1374 credential was not provisioned; reconcile the protected original") from None
    print(f"UIF-1374 credential identity matched; encrypted_sha256={digest}")
