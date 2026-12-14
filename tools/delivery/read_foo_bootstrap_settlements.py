"""Read exact retained no-write reports; never settle or retry an effect.

The caller authenticates the complete capture, historical lease/fence inputs,
installed launch selection, and continuous exclusion in verify_scope().  A
successful read proves only the listed reports were suppressed on the installed
managed Stock Codex path. It does not declare zero outstanding external writes,
release claims, or turn missing provider results into absent remote operations.
"""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
import stat

from uif.effect_authority import ClaimFence, pinned_sha
from uif.handoff_store import Hold, decode, digest, require, wire
from uif.stokowski_cloudflare.read_only_settlement import verified_native_result
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_held_settlements import _row_identity


@dataclass(frozen=True)
class SuppressedReportLease:
    """Authenticated historical claim inputs, not a new/current lease grant."""
    fence: ClaimFence
    attempt_id: str
    scope_sha256: str
    claim_sha256: str

    def __post_init__(self):
        require(type(self.fence) is ClaimFence and type(self.attempt_id) is str
                and bool(self.attempt_id), 'foo_bootstrap_settlement_lease')
        pinned_sha(self.scope_sha256)
        pinned_sha(self.claim_sha256)


def _directory(path, uid):
    require(isinstance(path, Path) and path.is_absolute() and path.resolve(strict=True) == path,
            'foo_bootstrap_settlement_directory')
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid in (0, uid)
            and not info.st_mode & 0o022, 'foo_bootstrap_settlement_directory')
    return info


def _read(fd, name, uid, limit):
    opened = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
    with os.fdopen(opened, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
                and before.st_uid in (0, uid) and not before.st_mode & 0o022
                and before.st_size <= limit, 'foo_bootstrap_settlement_file')
        raw = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
        current = os.stat(name, dir_fd=fd, follow_symlinks=False)
        require(_identity(before) == _identity(after) == _identity(current) and len(raw) <= limit,
                'foo_bootstrap_settlement_changed')
        return raw, (before.st_dev, before.st_ino, before.st_ctime_ns,
                     before.st_size, sha256(raw).hexdigest())


def bind_foo_bootstrap_settlements(*, read_verified_capture, read_verified_leases,
        service_config_path, service_config_sha256, verify_scope):
    """Return read() -> metadata-only proof for the complete captured cohort.

    read_verified_capture() returns a tuple of standard held settlement rows.
    read_verified_leases() returns SuppressedReportLease entries in the same
    issue-id order, with independently verified claim digests (including history).
    The root-protected configured-normal-launcher profile pins stock.workspace_root
    and UID. verify_scope() must authenticate that profile's actual installed
    service selection and uninterrupted exclusion of Native/workspace writers.
    Journal directories are private Native-owned originals, not root-owned ones;
    their exact measured inventories and captured workspace inode are included.
    All inputs and files are reread; failure never requests an external effect.
    """
    require(all(callable(port) for port in
            (read_verified_capture, read_verified_leases, verify_scope)),
            'foo_bootstrap_settlement_binding')
    pin = pinned_sha(service_config_sha256)
    path = Path(service_config_path)

    def profile():
        require(verify_scope() is True, 'foo_bootstrap_settlement_scope')
        config = protected_record(path)
        require(digest(config) == pin and config.get('schema') == 'uif.foo-configured-normal-launcher/1'
                and type(config.get('stock')) is dict, 'foo_bootstrap_settlement_config')
        stock = config['stock']
        require(type(stock.get('uid')) is int and stock['uid'] > 0
                and type(stock.get('workspace_root')) is str,
                'foo_bootstrap_settlement_config')
        root = Path(stock['workspace_root'])
        _directory(root, stock['uid'])
        return config, root, stock['uid']

    def sample(rows, leases, root, uid):
        identities = [_row_identity(row) for row in rows]
        require(identities == sorted(identities) and len(set(identities)) == len(identities)
                and len({row['issue_id'] for row in rows}) == len(rows)
                and len({row['issue_identifier'] for row in rows}) == len(rows)
                and len({row['session_id'] for row in rows}) == len(rows),
                'foo_bootstrap_settlement_cohort')
        result = []
        for row, lease in zip(rows, leases, strict=True):
            fence = lease.fence
            require(row['project'] == 'UIF' and row['state_name'] == 'investigate'
                    and row['issue_id'] == fence.scope.key.issue_id
                    and row['session_id'] == lease.attempt_id,
                    'foo_bootstrap_settlement_identity')
            workspace = root / row['issue_identifier']
            info = _directory(workspace, uid)
            require(digest(dict(path=str(workspace), device=info.st_dev, inode=info.st_ino))
                    == row['workspace_sha256'], 'foo_bootstrap_settlement_workspace')
            settlement_dir = workspace / '.stokowski'
            _directory(settlement_dir, uid)
            with _opened(settlement_dir) as fd:
                raw, settled_inventory = _read(fd, 'settlement.json', uid, 512 * 1024)
            record = decode(raw, limit=512 * 1024)
            require(sha256(raw).hexdigest() == row['settlement_sha256'] and type(record) is dict
                    and record.get('issue_id') == row['issue_id']
                    and record.get('identifier') == row['issue_identifier']
                    and record.get('state') == row['state_name']
                    and record.get('attempt') == row['attempt']
                    and record.get('session_id') == lease.attempt_id
                    and record.get('scope_sha256') == lease.scope_sha256
                    and record.get('kind') == 'worker' and record.get('phase') == 'report-unknown'
                    and record.get('original_status') == 'succeeded' and record.get('report_posted') is False
                    and record.get('no_write_report_suppressed') is True
                    and 'expected_report_body' not in record and 'post_disposition' not in record
                    and not record.get('attempted') and not record.get('publication_event')
                    and type(record.get('run')) is int and record['run'] > 0,
                    'foo_bootstrap_settlement_suppressed')
            _directory(workspace / '.git', uid)
            journal = workspace / '.git/uif-original-effects'
            journal_info = _directory(journal, uid)
            original = digest(dict(kind='uif.native-codex-turn/1', issue_id=row['issue_id'],
                                   attempt_id=lease.attempt_id))
            report = digest(dict(attempt=lease.attempt_id, slot='_publish_run_report',
                                 kind='comment', issue=row['issue_id'])) + '.linear'
            with _opened(journal) as fd:
                names = sorted(os.listdir(fd))
                require(len(names) <= 512 and report not in names,
                        'foo_bootstrap_settlement_report_original_exists')
                contents = {name: _read(fd, name, uid, 256 * 1024) for name in names}
                require(sorted(os.listdir(fd)) == names,
                        'foo_bootstrap_settlement_changed')
            require(original + '.codex-intent' in contents and original + '.codex-result' in contents,
                    'foo_bootstrap_settlement_provider_original')
            intent_pin, result_pin = verified_native_result(contents[original + '.codex-intent'][0],
                contents[original + '.codex-result'][0], fence, lease.attempt_id, original,
                record.get('result_text'))
            result.append(dict(issue_id=row['issue_id'], issue_identifier=row['issue_identifier'],
                attempt_id=lease.attempt_id, fence_sha256=digest(asdict(fence)),
                claim_sha256=lease.claim_sha256, settlement_sha256=row['settlement_sha256'],
                workspace_sha256=row['workspace_sha256'], intent_sha256=intent_pin,
                result_sha256=result_pin, report_original=report, report_disposition='suppressed',
                journal_inventory_sha256=digest(dict(device=journal_info.st_dev, inode=journal_info.st_ino,
                    files=[(name, contents[name][1]) for name in names])),
                settlement_inventory_sha256=digest(settled_inventory)))
        return tuple(result)

    def read():
        try:
            config, root, uid = profile()
            rows, leases = read_verified_capture(), read_verified_leases()
            require(type(rows) is tuple and 0 < len(rows) <= 256 and type(leases) is tuple
                    and len(rows) == len(leases) and all(type(lease) is SuppressedReportLease for lease in leases),
                    'foo_bootstrap_settlement_inputs')
            rows = tuple(decode(wire({'rows': rows}), limit=4 * 1024 * 1024)['rows'])
            first = sample(rows, leases, root, uid)
            require(read_verified_capture() == rows and read_verified_leases() == leases
                    and profile() == (config, root, uid), 'foo_bootstrap_settlement_changed')
            require(sample(rows, leases, root, uid) == first and profile() == (config, root, uid)
                    and read_verified_capture() == rows and read_verified_leases() == leases,
                    'foo_bootstrap_settlement_changed')
            return dict(schema='uif.foo-bootstrap-suppressed-reports/1', service_config_sha256=pin,
                        capture_sha256=digest(rows), rows=first, local_only=True)
        except Hold:
            raise
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise Hold('foo_bootstrap_settlement_unreadable') from error
    return read


@contextmanager
def _opened(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = os.fstat(fd)
        require(_identity(before) == _identity(path.lstat()), 'foo_bootstrap_settlement_changed')
        yield fd
        require(_identity(before) == _identity(os.fstat(fd)) == _identity(path.lstat()),
                'foo_bootstrap_settlement_changed')
    finally:
        os.close(fd)


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
