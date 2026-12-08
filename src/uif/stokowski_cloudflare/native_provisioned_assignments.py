"""Read the enrolled owner's bounded ordinary admission without editing the release."""
from dataclasses import asdict
import os
from pathlib import Path
import re
import stat
from uuid import UUID

from ..effect_authority import Scope, SourcePin, pinned_sha
from ..handoff_store import decode, require, wire
from ..quota_handoff import LinearKey
from .ordinary_provisioning import is_ordinary_no_write_stage
from .remote_authority import NativeAssignment


def _uuid(value):
    return isinstance(value, str) and re.fullmatch(
        r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', value) is not None


def _stable(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _read(path, limit):
    for parent in path.parents:
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                'ordinary_provisioning_directory')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        require(info.st_uid == 0 and stat.S_ISREG(info.st_mode)
                and stat.S_IMODE(info.st_mode) == 0o444 and info.st_nlink == 1
                and 0 < info.st_size <= limit, 'ordinary_provisioning_member')
        raw = stream.read(limit + 1)
        require(len(raw) == info.st_size and _stable(info) == _stable(os.fstat(fd))
                == _stable(path.lstat()), 'ordinary_provisioning_changed')
    return raw


def verify_record(raw, issue_id, *, schema, limit, identity, epoch, workspace_id):
    """Validate immutable, same-actor ordinary plan inputs before native use."""
    record = decode(raw, limit=limit)
    require(type(record) is dict and raw == wire(record)
            and record.keys() == {'schema', 'installation_sha256', 'authority', 'coordinator_epoch',
                                  'project', 'scope', 'assignment', 'admissions', 'grant_sha256'}
            and record['schema'] == schema and record['authority'] == asdict(identity)
            and type(record['coordinator_epoch']) is int and record['coordinator_epoch'] == epoch,
            'ordinary_provisioning_identity')
    pinned_sha(record['installation_sha256'])
    pinned_sha(record['grant_sha256'])
    scope = record['scope']
    key = scope['key']
    require(_uuid(issue_id) and str(UUID(issue_id)) == issue_id
            and key['issue_id'] == issue_id and key['workspace_id'] == workspace_id,
            'ordinary_provisioning_scope')
    typed = Scope(scope['repository_id'], LinearKey.from_record(key))
    require(asdict(typed) == scope, 'ordinary_provisioning_scope')
    data = record['assignment']
    require(type(data) is dict and data.keys() == {
        'project', 'workspace_root', 'scope_sha256', 'source', 'reconstruction_sha256', 'attempts',
        'review_of', 'workspace_binding', 'git_config_sha256', 'prepared_tree_sha256'}
        and data['project'] == record['project'] and data['review_of'] == {}
        and type(data['attempts']) is list and len(data['attempts']) == 1,
        'ordinary_provisioning_assignment')
    source = SourcePin(**data['source'])
    candidate = NativeAssignment(typed, source, data['reconstruction_sha256'], data['scope_sha256'],
                                 epoch, tuple(data['attempts']))
    root = Path(data['workspace_root'])
    binding = data['workspace_binding']
    require(root.is_absolute() and '..' not in root.parts and type(binding) is dict
            and binding.keys() == {'original_claim_id', 'path', 'device', 'inode'}
            and binding['original_claim_id'] == candidate.claim(identity).request_id
            and Path(binding['path']).parent == root
            and type(binding['device']) is int and binding['device'] >= 0
            and type(binding['inode']) is int and binding['inode'] > 0, 'ordinary_provisioning_workspace')
    pinned_sha(data['git_config_sha256'])
    pinned_sha(data['prepared_tree_sha256'])
    admissions = record['admissions']
    require(type(admissions) is dict and len(admissions) == 1, 'ordinary_provisioning_admissions')
    state, admission = next(iter(admissions.items()))
    require(is_ordinary_no_write_stage(record['project'], typed, source, state)
            and type(admission) is dict and admission == {
        'project': record['project'], 'scope_sha256': data['scope_sha256'],
        'attempt': data['attempts'][0], 'read_paths': [], 'write_roots': []},
        'ordinary_provisioning_admissions')
    return record


class AssignmentView(dict):
    """Preserve legacy entries; observe only immutable owner additions by UUID."""
    def __init__(self, static, lookup, project_issue_ids):
        super().__init__(static)
        self._lookup = lookup
        self._project_issue_ids = project_issue_ids

    def __missing__(self, issue):
        new = self._lookup(issue)
        if new is None:
            raise KeyError(issue)
        return new['assignment']

    def get(self, issue, default=None):
        try:
            return self[issue]
        except KeyError:
            return default

    def items(self):
        yield from super().items()
        for issue in self._project_issue_ids():
            if dict.__contains__(self, issue):
                continue
            new = self._lookup(issue)
            if new is not None:
                yield issue, new['assignment']


    def pending_release_items(self, project, running):
        yield from super().items()

        def pending(record):
            if record['project'] != project:
                return False
            binding = record['assignment']['workspace_binding']
            key = binding['original_claim_id']
            directory = Path(binding['path']) / '.git/uif-original-effects'
            if (directory / (key + '.released')).exists():
                return False
            historical = directory / (key + '.historical-read-only-completion')
            return (directory / (key + '.settled')).is_file() or historical.exists() or historical.is_symlink()

        for issue in self._project_issue_ids():
            if issue in self or issue in running:
                continue
            candidate = self._lookup(issue, pending)
            if candidate is not None:
                yield issue, candidate['assignment']


def owner_record(root, issue, *, schema, limit, identity, epoch, workspace_id, status, prefilter=None):
    if not _uuid(issue):
        return None
    try:
        raw = _read(root / (issue + '.json'), limit)
        record = verify_record(raw, issue, schema=schema, limit=limit, identity=identity,
                               epoch=epoch, workspace_id=workspace_id)
        # Optimization only: a local marker never authorizes release. A
        # selected original still passes the same remote and workspace checks.
        if prefilter is not None and not prefilter(record):
            return None
        live = status()
        require(live.get('role') == 'native' and live.get('stopped') is False
                and live.get('coordinator_epoch') == epoch
                and live.get('installation_sha256') == record['installation_sha256']
                == live.get('commissioned_sha256'), 'ordinary_provisioning_live_binding')
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        # One absent, malformed, or unavailable issue must not stop its peers.
        return None
    return record


def owner_record_ids(root):
    try:
        for p in root.iterdir():
            if p.suffix == '.json' and _uuid(p.stem):
                yield p.stem
    except OSError:
        return
