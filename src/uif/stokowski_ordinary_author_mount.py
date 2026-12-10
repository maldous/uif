"""Render or read back a pinned, issue-specific Foo Author ingress, without starts."""

import grp
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from .stokowski_trial_author_transport import OrdinaryAuthorEndpoint
from .stokowski_trial_foo_site import render_foo_trial_receiver, render_foo_trial_units


_RELEASE_ROOT = Path("/opt/uif-stokowski/ordinary-author")
_MAX_SOURCE = 4 * 1024 * 1024
_MAX_PACKAGE = 32 * 1024 * 1024


def _protected_read(path, pin, *, maximum):
    if (not isinstance(path, Path) or not path.is_absolute()
            or type(pin) is not str or not re.fullmatch(r"[0-9a-f]{64}", pin)
            or path.resolve(strict=True) != path):
        raise ValueError("Author receiver artifact is not independently pinned")
    for parent in path.parents:
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError("Author receiver artifact parent is not protected")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != 0 or before.st_nlink != 1
                or before.st_mode & 0o022 or not 0 < before.st_size <= maximum):
            raise ValueError("Author receiver artifact is not protected")
        body = stream.read(maximum + 1)
        after = path.lstat()
        if (not os.path.samestat(before, after) or after.st_ctime_ns != before.st_ctime_ns
                or len(body) != before.st_size or hashlib.sha256(body).hexdigest() != pin):
            raise ValueError("Author receiver artifact changed")
        return body


def render_mount_bundle(target, *, configuration, configuration_sha256, package, package_sha256,
                        publication_source, publication_sha256, group, output):
    """Emit only fixed unit/receiver bytes; never run or prepare an issue.

    Configuration is previously reviewed protected source containing the
    ordinary owner factory. This renderer does not execute that source,
    inspect credentials, create a relay, or select/enable a unit.
    """
    if type(target) is not OrdinaryAuthorEndpoint:
        raise ValueError("Expected the exact enrolled author issue")
    if configuration.parent != _RELEASE_ROOT / target.issue_id:
        raise ValueError("Owner configuration is not bound to this issue's release")
    if grp.getgrnam(group).gr_gid != target.client_uid:
        raise ValueError("Receiver group is not the enrolled Core service group")

    for path, pin, maximum in (
        (configuration, configuration_sha256, _MAX_SOURCE),
        (package, package_sha256, _MAX_PACKAGE),
        (publication_source, publication_sha256, _MAX_SOURCE),
    ):
        _protected_read(path, pin, maximum=maximum)

    receiver = configuration.parent / "receiver.py"
    rendered = render_foo_trial_receiver(
        configuration=configuration, configuration_sha256=configuration_sha256,
        package=package, package_sha256=package_sha256,
        publication_source=publication_source, publication_sha256=publication_sha256,
    )
    units = render_foo_trial_units(socket_path=target.path, receiver=receiver, group=group,
                                  ordinary_issue_id=target.issue_id)
    members = {"receiver.py": rendered, **{name: data.encode("ascii") for name, data in units.items()}}
    manifest = {
        "schema": "uif.foo-ordinary-author-mount/1", "issue": target.issue_id,
        "scope_sha256": target.scope_sha256, "socket": str(target.path),
        "receiver": str(receiver), "core_uid": target.client_uid,
        "configuration_sha256": configuration_sha256, "package_sha256": package_sha256,
        "publication_sha256": publication_sha256,
        "members": {name: hashlib.sha256(data).hexdigest() for name, data in members.items()},
    }
    members["manifest.json"] = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("ascii")
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        for name, data in sorted(members.items()):
            member = ZipInfo(name)
            member.create_system = 3
            member.external_attr = (stat.S_IFREG | 0o444) << 16
            archive.writestr(member, data)


def inspect_bound_ingress(target, *, unix_table=Path("/proc/net/unix")):
    """Inspect the real listener without connecting to a socket-activated service."""
    if type(target) is not OrdinaryAuthorEndpoint:
        raise ValueError("Expected the exact enrolled author issue")
    try:
        info = target.path.lstat()
    except FileNotFoundError:
        return {"status": "missing", "path": str(target.path)}
    for parent in target.path.parents:
        info_parent = parent.lstat()
        if (not stat.S_ISDIR(info_parent.st_mode) or info_parent.st_uid != target.owner_uid
                or info_parent.st_mode & 0o022):
            return {"status": "invalid-parent", "path": str(target.path)}
    if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != target.owner_uid
            or info.st_gid != target.client_uid or stat.S_IMODE(info.st_mode) != 0o660):
        return {"status": "invalid-socket", "path": str(target.path)}
    rows = []
    for line in unix_table.read_text(encoding="ascii").splitlines()[1:]:
        fields = line.split(maxsplit=7)
        if len(fields) == 8 and fields[7] == str(target.path) and fields[4] == "0001":
            rows.append((fields[3], fields[5]))
    status = "listener-bound" if rows.count(("00010000", "01")) == 1 else "not-listening"
    return {"status": status, "path": str(target.path)}
