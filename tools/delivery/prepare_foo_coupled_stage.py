"""Create-only owner-local protected staging; never write an installation target.

No CLI accepts caller-selected destinations. An independently pinned protected
owner enrollment fixes the parent and exact operation/manifest. Both image sets
and all retained predecessor payloads are staged together. An existing operation
is read-only reconciliation, including after partial preparation or lost replies.
"""
import errno
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from uif.effect_authority import pinned_sha
from uif.handoff_store import decode, digest, require, wire
from uif.stokowski_foo_isolation_artifacts import LIMIT, _metadata, _path, _read

_FILE = dict(uid=0, gid=0, mode=0o444, acl=None)
_ORIGINAL = dict(uid=0, gid=0, mode=0o400, acl=None)
_NAME = re.compile(r'payloads/(predecessor|forward|inverse)/[0-9a-f]{64}-[0-9a-f]{64}')


def _root():
    require(os.getresuid() == (0, 0, 0), 'foo_coupled_stage_root')


def _directory(fd):
    value = os.fstat(fd)
    require(stat.S_ISDIR(value.st_mode) and value.st_uid == 0
            and not value.st_mode & 0o022, 'foo_coupled_stage_directory')


def _open_parent(path):
    """Traverse without symlinks or unprotected ancestor directories."""
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        _directory(fd)
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = child
            _directory(fd)
        return fd
    except BaseException:
        os.close(fd)
        raise


def _acl(fd):
    try:
        return os.getxattr(fd, 'system.posix_acl_access').hex()
    except OSError as error:
        if error.errno in (errno.ENODATA, errno.ENOTSUP):
            return None
        raise


def _set_acl(fd, value):
    if value is None:
        try:
            os.removexattr(fd, 'system.posix_acl_access')
        except OSError as error:
            if error.errno not in (errno.ENODATA, errno.ENOTSUP):
                raise
    else:
        os.setxattr(fd, 'system.posix_acl_access', bytes.fromhex(value))


def _custody(fd):
    value = os.fstat(fd)
    return dict(uid=value.st_uid, gid=value.st_gid, mode=stat.S_IMODE(value.st_mode), acl=_acl(fd))


def _put(directory, name, raw, custody):
    """An exclusive new inode only; partial failures remain for reconciliation."""
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                 0o600, dir_fd=directory)
    try:
        with os.fdopen(os.dup(fd), 'wb') as stream:
            stream.write(raw)
            stream.flush()
        os.fchown(fd, custody['uid'], custody['gid'])
        os.fchmod(fd, custody['mode'])
        _set_acl(fd, custody['acl'])
        require(_custody(fd) == custody, 'foo_coupled_stage_custody')
        os.fsync(fd)
    finally:
        os.close(fd)
    os.fsync(directory)


def _verify(directory, name, raw, custody):
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
    try:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
                and before.st_size == len(raw) and _custody(fd) == custody,
                'foo_coupled_stage_custody')
        parts, remaining = [], len(raw)
        while remaining:
            part = os.read(fd, min(65536, remaining))
            require(bool(part), 'foo_coupled_stage_changed')
            parts.append(part)
            remaining -= len(part)
        require(not os.read(fd, 1) and b''.join(parts) == raw, 'foo_coupled_stage_changed')
        after = os.fstat(fd)
        named = os.stat(name, dir_fd=directory, follow_symlinks=False)
        fields = ('st_dev', 'st_ino', 'st_nlink', 'st_mode', 'st_uid', 'st_gid',
                  'st_size', 'st_ctime_ns', 'st_mtime_ns')
        require(all(getattr(before, key) == getattr(after, key) == getattr(named, key) for key in fields)
                and _custody(fd) == custody, 'foo_coupled_stage_changed')
    finally:
        os.close(fd)


def _subdirectory(parent, name):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
    try:
        _directory(fd)
        require(stat.S_IMODE(os.fstat(fd).st_mode) == 0o700, 'foo_coupled_stage_directory_mode')
        return fd
    except BaseException:
        os.close(fd)
        raise


def _plan(payloads, manifest, stage):
    require(type(payloads) is dict and 0 < len(payloads) <= 12288
            and type(manifest) is dict and manifest.get('schema') == 'uif.foo-isolation-coupled-artifacts/1'
            and type(manifest.get('members')) is dict, 'foo_coupled_stage_inputs')
    expected = {}
    for target, row in manifest['members'].items():
        _path(target)
        require(type(row) is dict and set(row) == {'role', 'kind', 'predecessor', 'forward', 'inverse'},
                'foo_coupled_stage_member')
        for direction in ('predecessor', 'forward', 'inverse'):
            image = row.get(direction)
            if image is None:
                continue
            require(type(image) is dict and set(image) == {'artifact', 'custody'}
                    and type(image['artifact']) is dict and set(image['artifact']) == {'path', 'sha256'},
                    'foo_coupled_stage_image')
            _metadata(image['custody'])
            pinned_sha(image['artifact']['sha256'])
            path = _path(image['artifact']['path'])
            # Measured Authority/standby trust records stay in place, unread.
            if (row.get('role') in ('authority', 'standby') and row.get('kind') == 'configuration'
                    and Path(target).name == 'receiver.json' and path == Path(target)):
                continue
            require(path.is_relative_to(stage), 'foo_coupled_stage_artifact_path')
            name = str(path.relative_to(stage))
            require(_NAME.fullmatch(name) and name.split('/')[1] == direction
                    and name.rsplit('/', 1)[1] == sha256(target.encode()).hexdigest() + '-' + image['artifact']['sha256'],
                    'foo_coupled_stage_artifact_name')
            require(name not in expected, 'foo_coupled_stage_duplicate')
            expected[name] = dict(sha256=image['artifact']['sha256'], custody=image['custody'])
    require(set(payloads) == set(expected), 'foo_coupled_stage_payload_inventory')
    for name, image in payloads.items():
        require(type(image) is dict and set(image) == {'raw', 'custody'}
                and type(image['raw']) is bytes and 0 < len(image['raw']) <= LIMIT
                and sha256(image['raw']).hexdigest() == expected[name]['sha256']
                and image['custody'] == expected[name]['custody'], 'foo_coupled_stage_payload')
    return expected


def prepare(*, enrollment_path, enrollment_sha256, payloads, manifest, manifest_sha256, check=False):
    """Stage exact builder outputs under a pinned owner enrollment, or read only.

    Enrollment schema uif.foo-coupled-stage-enrollment/1 has stage_parent (existing
    root-owned protected directory), installation_sha256, operation_sha256,
    held_intent_sha256, manifest_sha256. Stage basename is operation_sha256.
    Inputs are bytes, not paths to read or execute. Enrollment is independently
    pinned by the existing owner. This grants no stop, review, claim or selection.

    check=True creates nothing, including when no stage exists. Existing stages
    always verify the exact original, full inventory, bytes and metadata, never
    resume writes. Incomplete/unknown state fails and remains untouched. A new
    stage records original.json before any payload, then payloads and manifest.
    Final manifest root:root 0444; original root:root 0400; directories 0700.
    """
    _root()
    require(type(check) is bool, 'foo_coupled_stage_check')
    require(type(manifest) is dict and len(wire(manifest)) <= LIMIT, 'foo_coupled_stage_manifest')
    pinned_sha(enrollment_sha256)
    pinned_sha(manifest_sha256)
    enrollment = decode(_read(_path(str(enrollment_path)), enrollment_sha256), limit=LIMIT)
    require(set(enrollment) == {'schema', 'stage_parent', 'installation_sha256',
        'operation_sha256', 'held_intent_sha256', 'manifest_sha256'}
        and enrollment['schema'] == 'uif.foo-coupled-stage-enrollment/1', 'foo_coupled_stage_enrollment')
    for key in ('installation_sha256', 'operation_sha256', 'held_intent_sha256', 'manifest_sha256'):
        pinned_sha(enrollment[key])
        require(manifest.get(key) == enrollment[key] if key != 'manifest_sha256'
                else digest(manifest) == manifest_sha256 == enrollment[key], 'foo_coupled_stage_scope')
    parent = _path(enrollment['stage_parent'])
    stage = parent / enrollment['operation_sha256']
    expected = _plan(payloads, manifest, stage)
    original = wire(dict(schema='uif.foo-coupled-stage-original/1', enrollment_sha256=enrollment_sha256,
        operation_sha256=enrollment['operation_sha256'], manifest_sha256=manifest_sha256,
        payloads_sha256=digest(expected)))
    parent_fd = _open_parent(parent)
    try:
        exists = True
        try:
            stage_fd = _subdirectory(parent_fd, stage.name)
        except FileNotFoundError:
            exists = False
            if check:
                return dict(status='not-prepared', stage=str(stage), manifest_sha256=manifest_sha256)
            os.mkdir(stage.name, 0o700, dir_fd=parent_fd)
            os.fsync(parent_fd)
            stage_fd = _subdirectory(parent_fd, stage.name)
        try:
            if not exists:
                _put(stage_fd, 'original.json', original, _ORIGINAL)
                os.mkdir('payloads', 0o700, dir_fd=stage_fd)
                os.fsync(stage_fd)
                payload_fd = _subdirectory(stage_fd, 'payloads')
                try:
                    for direction in ('predecessor', 'forward', 'inverse'):
                        os.mkdir(direction, 0o700, dir_fd=payload_fd)
                        os.fsync(payload_fd)
                        direction_fd = _subdirectory(payload_fd, direction)
                        try:
                            for name, image in sorted(payloads.items()):
                                if name.split('/')[1] == direction:
                                    _put(direction_fd, name.split('/')[2], image['raw'], image['custody'])
                        finally:
                            os.close(direction_fd)
                finally:
                    os.close(payload_fd)
                _put(stage_fd, 'manifest.json', wire(manifest), _FILE)
            _verify(stage_fd, 'original.json', original, _ORIGINAL)
            require(set(os.listdir(stage_fd)) == {'original.json', 'payloads', 'manifest.json'},
                    'foo_coupled_stage_inventory')
            payload_fd = _subdirectory(stage_fd, 'payloads')
            try:
                require(set(os.listdir(payload_fd)) == {'predecessor', 'forward', 'inverse'},
                        'foo_coupled_stage_inventory')
                for direction in ('predecessor', 'forward', 'inverse'):
                    direction_fd = _subdirectory(payload_fd, direction)
                    try:
                        selected = {name.split('/')[2]: image for name, image in payloads.items()
                                    if name.split('/')[1] == direction}
                        require(set(os.listdir(direction_fd)) == set(selected), 'foo_coupled_stage_inventory')
                        for name, image in selected.items():
                            _verify(direction_fd, name, image['raw'], image['custody'])
                    finally:
                        os.close(direction_fd)
            finally:
                os.close(payload_fd)
            _verify(stage_fd, 'manifest.json', wire(manifest), _FILE)
            named = os.stat(stage.name, dir_fd=parent_fd, follow_symlinks=False)
            current = os.fstat(stage_fd)
            require((named.st_dev, named.st_ino) == (current.st_dev, current.st_ino), 'foo_coupled_stage_changed')
            return dict(status='verified-existing' if exists else 'prepared', stage=str(stage),
                        manifest_sha256=manifest_sha256, payload_count=len(payloads))
        finally:
            os.close(stage_fd)
    finally:
        os.close(parent_fd)
