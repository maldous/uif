"""Read enrolled Foo custody while the caller holds the retirement fence."""
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.native_workspace_preparation import _BUNDLE_LIMIT
from .stokowski_cloudflare.ordinary_assignment_writer import _grant_key
from .stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant
from .stokowski_cloudflare.ordinary_provisioning import PROVISIONING_ROOT
from .stokowski_cloudflare.ordinary_standing_intake import _key as standing_key
from .stokowski_foo_admission_publisher_inbox import _SCHEMA as publisher_schema
from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration

_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_RECORD = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_MAX_RECORD = 4 * 1024 * 1024
_MAX_INVENTORY_BYTES = 128 * 1024 * 1024
# The enrolled source root is unique. Its top-level Git bundles are
# streamed in 256 KiB chunks, independently of the decoded journal budget.
_MAX_STREAMED_BUNDLE_BYTES = 256 * 1024 * 1024
_MAX_MEMBERS = 8192
_GIT_DIRECTORIES = frozenset(('refs', 'refs/heads', 'refs/tags', 'objects', 'objects/info',
                              'objects/pack', 'branches', 'info', 'hooks'))
_GIT_DOCUMENTS = frozenset(('HEAD', 'config', 'description', 'info/exclude'))
_BARE_CONFIG = b'[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = true\n'
_LINEAR_LOCK = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*-linear-originals/'
                          r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.lock')


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def _directory(path, uids, *, private=False):
    require(isinstance(path, Path) and path.is_absolute() and path != Path('/')
            and '..' not in path.parts, 'foo_retirement_custody_path')
    fd = os.open('/', _DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, _DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        before = os.fstat(fd)
        require(before.st_uid in uids and not before.st_mode & 0o022
                and (not private or stat.S_IMODE(before.st_mode) == 0o700),
                'foo_retirement_custody_directory')
        yield fd
        require(_identity(before) == _identity(os.fstat(fd)) == _identity(path.lstat()),
                'foo_retirement_custody_changed')
    finally:
        os.close(fd)


def _absent(fd, names):
    for name in names:
        try:
            os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        raise Hold('foo_retirement_custody_subject_present')


def _ordinary_assignment_absent(issue_id):
    # The legacy standing writer cannot create this protected root. Verify
    # its parent even when the standing assignment route is unprovisioned.
    with _directory(PROVISIONING_ROOT.parent, (0,)) as parent:
        try:
            os.stat(PROVISIONING_ROOT.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return
        with _directory(PROVISIONING_ROOT, (0,)) as assignments:
            _absent(assignments, (issue_id + '.json',))


def _immutable_record(fd, name, before, *, bundle=False, empty_lock=False):
    limit = _BUNDLE_LIMIT if bundle else _MAX_RECORD
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
            and (before.st_size == 0 if empty_lock else 0 < before.st_size <= limit),
            'foo_retirement_custody_record')
    handle = os.open(name, _RECORD, dir_fd=fd)
    with os.fdopen(handle, 'rb') as stream:
        require(_identity(before) == _identity(os.fstat(stream.fileno())),
                'foo_retirement_custody_changed')
        if bundle:
            checksum = sha256()
            remaining = before.st_size
            while remaining:
                raw = stream.read(min(256 * 1024, remaining))
                require(bool(raw), 'foo_retirement_custody_changed')
                checksum.update(raw)
                remaining -= len(raw)
            require(not stream.read(1), 'foo_retirement_custody_changed')
            result = checksum.hexdigest()
        else:
            result = stream.read(before.st_size + 1)
            require(len(result) == before.st_size, 'foo_retirement_custody_changed')
        require(_identity(before) == _identity(os.fstat(stream.fileno()))
                == _identity(os.stat(name, dir_fd=fd, follow_symlinks=False)),
                'foo_retirement_custody_changed')
    return result


def _native_dispatch_named(fd, name, uid):
    marker = 'ordinary-dispatch.original'
    try:
        info = os.stat(marker, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    require(info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o600
            and info.st_size <= 32768, 'foo_retirement_custody_record')
    raw = _immutable_record(fd, marker, info)
    record = decode(raw, limit=32768)
    return (type(record) is dict and set(record) == {'key', 'preimage_sha256'}
            and type(record['key']) is dict and 'scope' in record['key']
            and digest(record['key']) == name and raw == wire(record))


def _confined_git_member(relative, mode, directory):
    repository, _, member = relative.partition('/')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*\.git', repository):
        return False
    if directory:
        return mode == 0o775 and member in _GIT_DIRECTORIES
    return (mode == 0o664 and member in _GIT_DOCUMENTS
            or mode == 0o775 and re.fullmatch(r'hooks/[a-z0-9-]+\.sample', member) is not None)


def _journal(index, opaque, role, fd, uid, pattern, remaining, prefix='', *, depth=0,
             native_device=None, private_native=False):
    require(depth <= 8 and len(index) <= _MAX_MEMBERS, 'foo_retirement_custody_inventory_bound')
    bundle_remaining = _MAX_STREAMED_BUNDLE_BYTES if role == 'native-source' and depth == 0 else 0
    with os.scandir(fd) as entries:
        names = []
        for entry in entries:
            require(len(index) + len(names) < _MAX_MEMBERS, 'foo_retirement_custody_inventory_bound')
            names.append(entry.name)
    for name in sorted(names):
        relative = prefix + name
        require(pattern.search(os.fsencode(relative)) is None, 'foo_retirement_custody_subject_present')
        before = os.stat(name, dir_fd=fd, follow_symlinks=False)
        mode = stat.S_IMODE(before.st_mode)
        directory = stat.S_ISDIR(before.st_mode)
        # The same owner/group and device must remain behind both 0700
        # ancestors. A general group-writable journal is still disallowed.
        same_private_lane = (private_native and before.st_dev == native_device and before.st_gid == uid)
        confined = (same_private_lane and (directory or stat.S_ISREG(before.st_mode))
                    and _confined_git_member(relative, mode, directory))
        require(before.st_uid == uid and (not before.st_mode & 0o022 or confined),
                'foo_retirement_custody_member')
        bundle = role == 'native-source' and name.lower().endswith('.bundle')
        if bundle:
            require(depth == 0 and re.fullmatch(r'[0-9a-f]{64}\.bundle', name)
                    and before.st_gid == uid and mode == 0o444 and stat.S_ISREG(before.st_mode),
                    'foo_retirement_custody_source_bundle')
        if directory:
            child = os.open(name, _DIRECTORY, dir_fd=fd)
            try:
                require(_identity(before) == _identity(os.fstat(child)),
                        'foo_retirement_custody_changed')
                index.append((role, relative, None))
                if role == 'native' and depth == 0:
                    if not _native_dispatch_named(child, name, uid):
                        opaque['native'].append(name)
                    private_native = (native_device == before.st_dev and uid == before.st_gid
                                      and mode == 0o700)
                remaining = _journal(index, opaque, role, child, uid, pattern, remaining,
                                     relative + '/', depth=depth + 1, native_device=native_device,
                                     private_native=private_native)
                require(_identity(before) == _identity(os.fstat(child))
                        == _identity(os.stat(name, dir_fd=fd, follow_symlinks=False)),
                        'foo_retirement_custody_changed')
            finally:
                os.close(child)
            continue
        if bundle:
            bundle_remaining -= before.st_size
            require(bundle_remaining >= 0, 'foo_retirement_custody_inventory_bound')
            index.append((role, relative, _immutable_record(fd, name, before, bundle=True)))
            opaque['source-bundles'].append(relative)
            continue
        remaining -= before.st_size
        require(remaining >= 0, 'foo_retirement_custody_inventory_bound')
        empty_lock = (same_private_lane and mode == 0o600 and before.st_size == 0
                      and _LINEAR_LOCK.fullmatch(relative) is not None)
        raw = _immutable_record(fd, name, before, empty_lock=empty_lock)
        require(pattern.search(raw) is None, 'foo_retirement_custody_subject_present')
        # JSON records can spell an issue token with escaped characters.
        # A confined bare Git cache has an INI section header, not a JSON
        # array. Match only the complete empty-repository configuration.
        bare_config = (same_private_lane and _confined_git_member(relative, mode, False)
                       and relative.partition('/')[2] == 'config' and raw == _BARE_CONFIG)
        if not bare_config and raw.lstrip().startswith((b'{', b'[')):
            normalized = wire(decode(raw, limit=_MAX_RECORD))
            require(pattern.search(normalized) is None, 'foo_retirement_custody_subject_present')
        index.append((role, relative, sha256(raw).hexdigest()))
    return remaining


def _retirement_custody_inventory(*, config, hint, control, native, issue_identifier, grants):
    require(type(config) is FooNormalOwnerConfiguration and type(hint) is OrdinaryAdmissionCandidate
            and hint.project == 'UIF' and type(issue_identifier) is str
            and re.fullmatch(r'UIF-[0-9]+', issue_identifier)
            and type(control) is dict and type(native) is dict,
            'foo_retirement_custody_binding')
    installation = config.installation_sha256
    control_uid, native_uid = config.control_endpoint.uid, config.native_workspace_endpoint.uid
    require((control['installation_sha256'], control['release_binding_sha256'], control['control_uid'],
             Path(control['workspace_roots']['UIF'])) ==
            (installation, config.release_sha256, control_uid, config.workspace_root)
            and type(control['coordinator_epoch']) is int and control['coordinator_epoch'] > 0,
            'foo_retirement_custody_control')
    require(type(grants) is tuple and len(grants) == 2 and all(type(g) is FirstOrdinaryGrant
            and g.scope.key.issue_id == hint.issue_id
            and g.source.repository == 'maldous/uif' for g in grants)
            and grants[0].scope == grants[1].scope
            and grants[0].request_id != grants[1].request_id and grants[0].attempt_id != grants[1].attempt_id,
            'foo_retirement_custody_grants')
    keys = tuple(_grant_key(grant) for grant in grants)
    standing = standing_key(hint, installation)
    scope = asdict(grants[0].scope)
    standing_writer = digest({'scope': scope, 'attempt': standing})
    workspace_keys = tuple(digest({'stage': 'workspace', 'scope': scope, 'attempt': attempt})
                           for attempt in (standing, *(grant.attempt_id for grant in grants)))
    author_journals = tuple('author-grant-' + digest({'installation': installation, 'body': grant.body()})
                            for grant in grants)
    publication = digest({'schema': publisher_schema, 'release_sha256': config.release_sha256,
                          'hint': asdict(hint)})
    # Use whole tokens so, for example, UIF-12 does not match UIF-123.
    tokens = (hint.issue_id, hint.scope_sha256, issue_identifier, standing, standing_writer, *keys,
              *author_journals, *(grant.request_id for grant in grants), *(grant.attempt_id for grant in grants))
    pattern = re.compile(rb'(?<![a-z0-9])(?:' + b'|'.join(re.escape(token.encode()) for token in tokens)
                         + rb')(?![a-z0-9])', re.IGNORECASE)

    with _directory(config.workspace_root, (0, native_uid)) as fd:
        _absent(fd, (issue_identifier,))
    with _directory(config.admission_leaves, (0,)) as fd:
        _absent(fd, (hint.issue_id + '.json',))
    _ordinary_assignment_absent(hint.issue_id)

    journals = (
        ('control-decisions', Path(control['decision_root']), control_uid, True,
         ('normal-delivery-' + hint.issue_id, *author_journals,
          *(key + '.placement-decision' for key in (*keys, standing_writer)))),
        ('control-writer', Path(control['writer_journal_root']), control_uid, True,
         (standing + '.standing-admission', standing_writer, *keys)),
        ('control-completions', Path(control['completion_root']), control_uid, True, ()),
        ('native', Path(native['journal_root']), native_uid, True, workspace_keys),
        ('native-source', Path(native['source_records']), 0, False, ()),
        ('publisher', config.publisher_journal, 0, True, (publication + '.request', publication + '.published')),
    )
    require(len({path for _, path, _, _, _ in journals}) == len(journals),
            'foo_retirement_custody_root_alias')
    index, opaque = [], {'native': [], 'source-bundles': []}
    remaining = _MAX_INVENTORY_BYTES
    for role, path, uid, private, absent in journals:
        with _directory(path, (uid,), private=private) as fd:
            _absent(fd, absent)
            info = os.fstat(fd)
            native_device = (info.st_dev if role == 'native' and info.st_uid == info.st_gid
                             and stat.S_IMODE(info.st_mode) == 0o700 else None)
            remaining = _journal(index, opaque, role, fd, info.st_uid, pattern, remaining,
                                 native_device=native_device)
    return {'schema': 'uif.foo-retirement-custody-inventory/1', 'installation_sha256': installation,
            'release_sha256': config.release_sha256, 'coordinator_epoch': control['coordinator_epoch'],
            'hint': asdict(hint), 'issue_identifier': issue_identifier,
            'grant_sha256': [digest(grant.body()) for grant in grants], 'members': index,
            'opaque_native_directories': opaque['native'], 'opaque_source_bundles': opaque['source-bundles']}


def verify_retirement_custody(*, config, hint, control, native, issue_identifier, grants, inventory_sha256):
    """Reject subject originals and require the separately reviewed unrelated inventory."""
    try:
        inventory = _retirement_custody_inventory(config=config, hint=hint, control=control,
            native=native, issue_identifier=issue_identifier, grants=grants)
        require(digest(inventory) == pinned_sha(inventory_sha256), 'foo_retirement_custody_inventory_pin')
        return True
    except Hold:
        raise
    except (OSError, KeyError, TypeError, RecursionError, ValueError):
        raise Hold('foo_retirement_custody_unavailable') from None
