"""Build a detached COM-04 unit proposal for Foo's private, file-backed UIF writer."""

import argparse
import hashlib
import io
import os
from pathlib import Path
import stat
import re
import sys
from zipfile import ZipFile, ZipInfo

from uif.stokowski_stock_launch_boundary import (render_stock_writer_launch_dropin,
                                                 verify_stock_writer_launch_directory)


if __package__:
    from .guarded_service_upgrade import protected_open, protected_parents
else:  # Direct tools/delivery script invocation.
    from guarded_service_upgrade import protected_open, protected_parents


_RELEASE = "uif1359-stock-writer-54d9134"
_SERVICE = _RELEASE + ".service"
_PROFILE = f"/var/lib/uif-stokowski/{_RELEASE}/profile"
_POLICY_ROOT = f"/etc/uif-stokowski/{_RELEASE}/policies"
_EXECUTABLE = ("/usr/lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/"
               "vendor/x86_64-unknown-linux-musl/bin/codex")
_PIN = re.compile("[a-f0-9]{64}", re.ASCII)
_MAX_UNIT = 4096
_BUILD = "b76a027d6b210f9a8da7aaf321dd235c700f0ef7a794d4a5314b9af6c134f0f0"


def render_private_writer_proposal(policy_sha256):
    """Render one supported layout. The subscription owner supplies the private profile."""
    if not isinstance(policy_sha256, str) or not _PIN.fullmatch(policy_sha256):
        raise ValueError("Expected the exact private writer policy SHA-256")
    return f"""[Unit]
Description=UIF private stock author

[Service]
Type=simple
User=1000
Group=1000
RuntimeDirectory={_RELEASE}
RuntimeDirectoryMode=0700
UMask=0077
ProtectHome=yes
PrivateTmp=no
NoNewPrivileges=yes
ProtectSystem=full
Environment=HOME={_PROFILE}
Environment=CODEX_HOME={_PROFILE}
UnsetEnvironment=OPENAI_API_KEY CODEX_API_KEY OPENAI_BASE_URL
BindReadOnlyPaths={_POLICY_ROOT}/{policy_sha256}/config.toml:{_PROFILE}/config.toml
ExecStart={_EXECUTABLE} -c 'forced_login_method="chatgpt"' -c 'cli_auth_credentials_store="file"' app-server --listen unix:///run/{_RELEASE}/app.sock
""".encode("ascii")


def build_private_writer_bundle(unit, expected_unit_sha256):
    """Preserve approved bytes exactly. A bundle supplies no account or attempt authority."""
    if (type(unit) is not bytes or len(unit) > _MAX_UNIT
            or hashlib.sha256(unit).hexdigest() != expected_unit_sha256):
        raise ValueError("Private writer unit differs from its supplied SHA-256")
    prefix = f"BindReadOnlyPaths={_POLICY_ROOT}/".encode("ascii")
    policy = re.search(b"^" + re.escape(prefix) + b"([0-9a-f]{64})/", unit, re.MULTILINE)
    if policy is None or unit != render_private_writer_proposal(policy[1].decode("ascii")):
        raise ValueError("Unsupported private writer unit or policy binding")
    return {
        _SERVICE: unit,
        f"{_SERVICE}.d/40-protected-working-directory.conf": render_stock_writer_launch_dropin(_RELEASE),
    }


def _check_hash(path, maximum, expected):
    with protected_open(path, maximum) as stream:
        before = os.fstat(stream.fileno())
        result = hashlib.file_digest(stream, "sha256").hexdigest()
        after = path.lstat()
    if (result != expected or not os.path.samestat(before, after)
            or before.st_ctime_ns != after.st_ctime_ns):
        raise ValueError("Protected private writer input changed or differs from its pin")
    return before


def _profile_identity(info):
    return info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode, info.st_ctime_ns


def verify_owner_material(policy_sha256):
    """Read fixed nonsecret material and inspect the profile and mountpoint metadata."""
    render_private_writer_proposal(policy_sha256)
    executable = _check_hash(Path(_EXECUTABLE), 1024**3, _BUILD)
    if not executable.st_mode & (stat.S_IXGRP if executable.st_gid == 1000 else stat.S_IXOTH):
        raise ValueError("Private writer executable mode excludes the service")
    verify_stock_writer_launch_directory(_RELEASE)
    policy = _check_hash(Path(_POLICY_ROOT) / policy_sha256 / "config.toml", 1024**2, policy_sha256)
    if not policy.st_mode & (stat.S_IRGRP if policy.st_gid == 1000 else stat.S_IROTH):
        raise ValueError("Private writer policy mode excludes the service")
    profile = Path(_PROFILE)
    protected_parents(profile)
    info = profile.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 1000 or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("Expected an existing private UID 1000 writer profile")
    # Never follow or read a destination chosen inside the mutable profile.
    fd = os.open(profile, os.O_DIRECTORY | os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        initial = _profile_identity(info)
        if initial != _profile_identity(os.fstat(fd)):
            raise ValueError("Private writer profile changed during observation")
        target = os.stat("config.toml", dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(target.st_mode) or target.st_nlink != 1:
            raise ValueError("Expected a regular private writer policy mountpoint")
        if initial != _profile_identity(os.fstat(fd)) or initial != _profile_identity(profile.lstat()):
            raise ValueError("Private writer profile changed during observation")
    finally:
        os.close(fd)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--propose", metavar="POLICY_SHA256", help="write a unit proposal to stdout")
    mode.add_argument("--bundle", metavar="UNIT_SHA256",
                      help="read the independently pinned unit on stdin and write a detached ZIP")
    mode.add_argument("--check-owner-material", metavar="POLICY_SHA256",
                      help="verify the fixed public inputs and stat the existing private profile")
    args = parser.parse_args(argv)
    if args.check_owner_material is not None:
        verify_owner_material(args.check_owner_material)
        print("writer_layout_and_policy_verified=true")
        return
    if args.propose is not None:
        sys.stdout.buffer.write(render_private_writer_proposal(args.propose))
        return
    unit = sys.stdin.buffer.read(_MAX_UNIT + 1)
    members = build_private_writer_bundle(unit, args.bundle)
    buf = io.BytesIO()
    with ZipFile(buf, "w") as archive:
        for name, content in members.items():
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100444 << 16
            archive.writestr(entry, content)
    sys.stdout.buffer.write(buf.getvalue())


if __name__ == "__main__":
    main()
