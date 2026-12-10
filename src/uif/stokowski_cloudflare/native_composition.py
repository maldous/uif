"""Protected composition for the first OffMenu authority installation.

This module plugs into the existing launcher. It does not select issues, create
workspaces, start a second worker, recover old local claims, or own a repository
credential. The issue owner's approved reconstruction and the server-side grant
must independently agree before the native dispatch can consume a retry.
"""
import asyncio
import ctypes
from base64 import b64encode
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from functools import wraps
from datetime import UTC, datetime, timedelta
from hashlib import sha1, sha256
from importlib.resources import files
from inspect import Parameter, getsource, signature
from pathlib import Path
from secrets import token_hex
from tempfile import NamedTemporaryFile
from threading import Event, RLock, current_thread
import subprocess
import os
import re
import stat
import time
from urllib.parse import urlsplit
from uuid import UUID

from ..effect_authority import AuthorityIdentity, ClaimFence, Completion, Operation, Scope, SourcePin, pinned_sha
from ..handoff_store import Hold, decode, digest, require, wire
from ..shared_issue_coordinator import _lease
from ..quota_handoff import LinearKey
from ..codex_metadata_bridge import CodexMetadataBinding, describe_codex_metadata
from ..provider_discovery import Adapter, MetadataAdapter, NormalProviderDiscovery
from ..provider_candidates import join_candidate_diagnostics
from ..provider_pool import PoolRequest, ProviderRoute, RouteAvailability
from .account_admission import (LIMIT_MILLINEURONS, MAX_EVIDENCE_AGE, FreeRoute,
                                allows_request, current_usage_evidence)
from .budget import BudgetRefused
from .client import FreeAdmissionWindow
from .client import MODEL_RESERVATIONS
from . import client as workers_ai_client
from .assessment_readiness import parse_assessment_report
from .native import _native_report
from .remote_authority import (AccessTransport, AuthorityUnavailable, HistoricalClaimRequired,
                               NativeAssignment, RemoteAuthority, UnixAuthorityTransport, protected_record)
from .intake import intake_identity
from .shared_admission import AccountReservationSnapshot, AccountUsageReceipt, NativeClaim
from .remote_source import SourceTools, pinned_members, review_diff

# Public read methods delegated to the original authenticated client.
_LINEAR_READS = frozenset({'fetch_candidate_issues', 'fetch_issue', 'fetch_issue_snapshots',
    'fetch_issue_states_by_ids', 'fetch_issues_by_states', 'fetch_comments', 'fetch_team_labels', 'close'})
# Exact native _publication_comments query. Stokowski owns pagination and
# completeness checks. The underlying GraphQL transport can also mutate.
_PUBLICATION_COMMENTS_QUERY_SHA256 = '74cbcfc005ced889591a1e7c2d0f289c759a0ce1e2824cbfdd7ce4a5de36b795'
# Native method text from the exact postimage of the reviewed assessment patch.
_VERIFIED_ASSESSMENT_REPORT_SINK_SHA256 = '1061be06c90156bf06f2cc9aafb8dfab6301c8f9560e0d1b5d0f61649630c28e'


class _HistoricalSettlementRequired(Hold):
    """The restored original, not a running ordinary settlement, lost current custody."""


def _preserve(directory, filename, content):
    """Save an original under the controller's private clone without replacing it."""
    directory.mkdir(mode=0o700, exist_ok=True)
    require(directory == directory.resolve(strict=True) and directory.is_dir()
            and not directory.stat().st_mode & 0o077, 'authority_private_receipt_directory')
    destination = directory / filename
    with NamedTemporaryFile(dir=directory) as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
        try:
            os.link(stream.name, destination)
        except FileExistsError:
            require(destination.resolve(strict=True) == destination and destination.is_file()
                    and destination.read_bytes() == content, 'authority_original_receipt_conflict')
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return destination


def _clock_file_identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _read_gate_clock(fd, name):
    """Read one exact bounded, stable original sidecar without following a link."""
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.geteuid()
                and stat.S_IMODE(before.st_mode) == 0o600 and before.st_nlink == 1
                and 0 < before.st_size <= 8192, 'authority_waiting_gate_clock_custody')
        raw = stream.read(8193)
        require(len(raw) == before.st_size and _clock_file_identity(before) ==
                _clock_file_identity(os.fstat(stream.fileno())) ==
                _clock_file_identity(os.stat(name, dir_fd=fd, follow_symlinks=False)),
                'authority_waiting_gate_clock_changed')
        return raw


def _publish_gate_clock(fd, name, raw):
    require(len(raw) <= 8192, 'authority_waiting_gate_clock_custody')
    _publish_private_original(fd, name, raw, prefix='.gate-clock-')


def _rename_private_noreplace(fd, source, destination, *, error):
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(fd, os.fsencode(source), fd, os.fsencode(destination), 1):
        number = ctypes.get_errno()
        raise OSError(number, error)


def _publish_private_original(fd, name, raw, *, prefix, before_publish=None):
    """Make a complete, fsynced record visible once, with no transient hardlink."""
    temp = prefix + token_hex(16)
    handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=fd)
    try:
        with os.fdopen(handle, 'wb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if before_publish is not None:
            before_publish()
        _rename_private_noreplace(fd, temp, name, error='authority_waiting_gate_clock_publish')
        os.fsync(fd)
    finally:
        try:
            os.unlink(temp, dir_fd=fd)
        except FileNotFoundError:
            pass


HANDOFF_RECEIPT_LIMIT = 2 * 1024 * 1024
HANDOFF_BUNDLE_LIMIT = 8 * 1024 * 1024


@dataclass(frozen=True)
class _RetainedHandoffOriginal:
    path: Path
    producer_sha256: str
    created: bool = True


@dataclass(frozen=True)
class NativeOwnerCandidateEvidence:
    """Verified producer-side observation, not an authorization or wire envelope."""

    raw: bytes
    handoff_sha256: str
    fence: ClaimFence


@contextmanager
def _handoff_directory(directory):
    """Open one fixed private owner handoff directory."""
    require(directory == directory.resolve(strict=True), 'authority_handoff_receipt_directory')
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        root = os.fstat(fd)
        require(root.st_uid == os.geteuid() and stat.S_IMODE(root.st_mode) == 0o700,
                'authority_handoff_receipt_directory')
        yield fd
        require(_clock_file_identity(root)[:6] == _clock_file_identity(directory.lstat())[:6],
                'authority_handoff_receipt_directory_changed')
    finally:
        os.close(fd)


def _retained_handoff_bytes(fd, name, limit):
    """Read one stable bounded member of the fixed private journal."""
    handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(handle, 'rb') as stream:
        start = os.fstat(stream.fileno())
        require(stat.S_ISREG(start.st_mode) and start.st_uid == os.geteuid()
                and stat.S_IMODE(start.st_mode) == 0o600 and start.st_nlink == 1
                and 0 < start.st_size <= limit, 'authority_handoff_receipt_custody')
        raw = stream.read(limit + 1)
        require(len(raw) == start.st_size and _clock_file_identity(start) ==
                _clock_file_identity(os.fstat(stream.fileno())) ==
                _clock_file_identity(os.stat(name, dir_fd=fd, follow_symlinks=False)),
                'authority_handoff_receipt_changed')
    return raw


def _retained_handoff_sha(fd, name, limit):
    return sha256(_retained_handoff_bytes(fd, name, limit)).hexdigest()


def _retain_handoff_original(directory, name, raw, limit):
    """Private producer commitment; verify existing exact bytes on collision."""
    require(0 < len(raw) <= limit, 'authority_handoff_receipt_custody')
    directory.mkdir(mode=0o700, exist_ok=True)
    pin = sha256(raw).hexdigest()
    with _handoff_directory(directory) as fd:
        try:
            _publish_private_original(fd, name, raw, prefix='.owner-handoff-')
            created = True
        except FileExistsError:
            created = False  # Reconcile only exact bounded existing bytes.
        require(_retained_handoff_sha(fd, name, limit) == pin,
                'authority_original_handoff_bytes_changed')
        os.fsync(fd)
    return _RetainedHandoffOriginal(directory / name, pin, created)


def _verify_producer_handoff(original, directory, candidate):
    require(type(original) is _RetainedHandoffOriginal and type(candidate) is str
            and re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', candidate)
            and original.path == directory / (candidate + '.json'),
            'authority_handoff_receipt_target')
    with _handoff_directory(directory) as fd:
        pin = _retained_handoff_sha(fd, original.path.name, HANDOFF_RECEIPT_LIMIT)
        require(pin == original.producer_sha256, 'authority_original_handoff_bytes_changed')
    return pin


def _verify_fresh_tree(path, head, *, git_env=None):
    tree = subprocess.check_output(['git', '--no-optional-locks', '-C', str(path), 'ls-tree',
                '-r', '-z', '--full-tree', head], timeout=15, stderr=subprocess.DEVNULL, env=git_env)
    for entry in tree.rstrip(b'\0').split(b'\0') if tree else ():
        fields, name = entry.split(b'\t', 1)
        mode, kind, oid = fields.split(b' ')
        file = path / os.fsdecode(name)
        require(file.parent.resolve(strict=True) == file.parent and kind == b'blob',
                'authority_source_tree_member')
        info = file.lstat()
        if mode == b'120000':
            require(stat.S_ISLNK(info.st_mode), 'authority_source_tree_mode')
            link = os.fsencode(os.readlink(file))
            actual = sha1(b'blob ' + str(len(link)).encode() + b'\0' + link).hexdigest()
        else:
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                    and (b'100755' if info.st_mode & 0o111 else b'100644') == mode,
                    'authority_source_tree_mode')
            blob = sha1(b'blob ' + str(info.st_size).encode() + b'\0')
            with file.open('rb') as stream:
                for chunk in iter(lambda: stream.read(65536), b''):
                    blob.update(chunk)
            actual = blob.hexdigest()
        require(actual.encode() == oid, 'authority_source_tree_bytes')


def _verify_source_checkout(path, source, git_config_sha256, review_postimage=None, *, git_env=None):
    # Check bytes BEFORE Git interprets repository-local settings. A shared
    # clone, a changed filter/credential helper or an executable hook is
    # not a source pin. The installer qualifies the specific config bytes.
    git_dir = path / '.git'
    cfg = git_dir / 'config'
    require(git_dir.is_dir() and git_dir.resolve() == git_dir and cfg.is_file()
            and cfg.resolve() == cfg and cfg.stat().st_nlink == 1
            and sha256(cfg.read_bytes()).hexdigest() == git_config_sha256
            and not (git_dir / 'commondir').exists()
            and not (git_dir / 'objects/info/alternates').exists()
            and not (git_dir / 'info/grafts').exists()
            and not (git_dir / 'refs/replace').exists(), 'authority_private_git_config')
    hooks = git_dir / 'hooks'
    require(not hooks.exists() or hooks.resolve() == hooks and all(
        f.is_file() and not f.is_symlink() and f.name.endswith('.sample')
        for f in hooks.iterdir()), 'authority_private_git_hooks')
    def git(*args):
        return subprocess.check_output(['git', '--no-optional-locks', '-C', str(path), *args],
                    timeout=3, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, env=git_env).strip()
    origins = {f'https://github.com/{source.repository}.git', f'https://github.com/{source.repository}',
               f'git@github.com:{source.repository}.git'}
    require(git('rev-parse','--absolute-git-dir') == str(path / '.git')
            and git('rev-parse','--path-format=absolute','--git-common-dir') == str(path / '.git')
            and git('remote','get-url','origin') in origins
            and git('merge-base', source.base, source.head) == source.base, 'authority_source_changed')
    observed = (git('rev-parse','HEAD'), git('rev-parse','HEAD^{tree}'), git('branch','--show-current'))
    if observed != (source.head, source.tree, source.branch):
        require(review_postimage is not None and observed == review_postimage
                and git('show','-s','--format=%P','HEAD') == source.head,
                'authority_source_changed')
    return path

def _clean_git_environment():
    # Ignore ambient Git config, object directories and SSH/git overrides.
    # The local config itself is still the caller's independently reviewed pin.
    return {'PATH': os.defpath, 'LC_ALL': 'C', 'GIT_CONFIG_NOSYSTEM': '1',
           'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_NO_REPLACE_OBJECTS': '1',
           'GIT_NO_LAZY_FETCH': '1', 'GIT_ALLOW_PROTOCOL': '', 'GIT_TERMINAL_PROMPT': '0'}


def observe_clean_assignment_workspace(path: Path, source: SourcePin, git_config_sha256: str):
    """Sequential, non-atomic checkout observation under exclusive trusted custody.

    Caller must already control the quiescent checkout and verified Git config.
    This does not create a lock, assignment, authority or atomic snapshot.
    """
    pinned_sha(git_config_sha256)
    require(path.is_absolute() and path.resolve(strict=True) == path and path.is_dir(),
            'authority_workspace_identity')
    info = path.stat()
    require(not info.st_mode & 0o077, 'authority_isolated_claim_workspace')

    env = _clean_git_environment()

    def observe():
        _verify_source_checkout(path, source, git_config_sha256, git_env=env)
        state = subprocess.check_output(['git', '--no-optional-locks', '-c', 'core.fsmonitor=false',
                      '-C', str(path), 'status', '--porcelain=v1', '-z', '--ignored',
                      '--untracked-files=all'], timeout=10, stdin=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL, env=env)
        require(not state and not (path / '.stokowski').exists(),
                'authority_dirty_workspace_needs_original_reconstruction')
        _verify_fresh_tree(path, source.head, git_env=env)

    # Qualify before walking any contents, then bracket a repeated validation
    # with matching inventories plus a recheck of checkout directory identity.
    observe()
    prepared = workspace_recovery_digest(path)
    observe()
    final_prepared = workspace_recovery_digest(path)
    final = path.stat()
    require(prepared == final_prepared, 'authority_private_initial_bytes_changed')
    require((info.st_dev, info.st_ino, info.st_mode) == (final.st_dev, final.st_ino, final.st_mode)
            and path.resolve(strict=True) == path, 'authority_isolated_claim_workspace')
    return {'path': str(path), 'device': info.st_dev, 'inode': info.st_ino,
            'git_config_sha256': git_config_sha256, 'prepared_tree_sha256': prepared}


def _require_unstarted_recipient_journals(path, entry_marker=None):
    # The checkout digest intentionally excludes both private effect stores.
    # A live successor fence can outlast its first effect or publisher handoff.
    for name in ('uif-original-effects', 'uif-owner-handoffs'):
        directory = path / '.git' / name
        try:
            info = directory.lstat()
        except FileNotFoundError:
            continue
        require(stat.S_ISDIR(info.st_mode), 'authority_recipient_journal_needs_reconciliation')
        with _handoff_directory(directory) as fd, os.scandir(fd) as entries:
            require(all(name == 'uif-original-effects' and item.name == entry_marker for item in entries),
                    'authority_recipient_journal_needs_reconciliation')


def workspace_recovery_digest(path, *, exclude_native_settlement=False):
    """Exact read-only inventory of retained private files and Git checkout metadata."""
    entries = []
    def add_file(p):
        if exclude_native_settlement and p == path / '.stokowski/settlement.json':
            return
        info = p.lstat()
        if stat.S_ISLNK(info.st_mode):
            value = {'link': os.readlink(p)}
        else:
            require(stat.S_ISREG(info.st_mode), 'authority_recovery_special_file')
            h = sha256()
            with p.open('rb') as stream:
                for chunk in iter(lambda: stream.read(65536), b''):
                    h.update(chunk)
            value = {'file_sha256': h.hexdigest()}
        entries.append([p.relative_to(path).as_posix(), stat.S_IMODE(info.st_mode), value])
    for folder, dirs, files in os.walk(path, followlinks=False):
        directory = Path(folder)
        dirs[:] = sorted(d for d in dirs if not (directory == path and d == '.git'))
        for name in dirs.copy():
            if (directory / name).is_symlink():
                add_file(directory / name)
                dirs.remove(name)
        for name in sorted(files):
            add_file(directory / name)
    for part in ('HEAD', 'index', 'config', 'packed-refs'):
        p = path / '.git' / part
        if p.exists():
            add_file(p)
    return digest(sorted(entries))


@dataclass(frozen=True)
class _VerifiedAssessmentReport:
    run: int
    raw: bytes
    body: str


@dataclass
class _FreshAssessmentExecution:
    claim: NativeClaim
    workspace: Path
    permit: object | None = None
    report: _VerifiedAssessmentReport | None = None


def _current_reservations(receipt, now):
    """Return only a bounded authority snapshot for this exact usage receipt."""
    if type(receipt) is not AccountUsageReceipt or type(now) is not datetime:
        return None
    proof = receipt.projection
    reported = receipt.reservation_snapshot
    try:
        reset = proof.covered_through.replace(hour=0, minute=0, second=0,
                                              microsecond=0) + timedelta(days=1)
    except (AttributeError, OverflowError, TypeError, ValueError):
        return None
    if (type(reported) is AccountReservationSnapshot
            and reported.receipt_sha256 == receipt.receipt_sha256
            and type(reported.observed_at) is int
            and proof.covered_through.timestamp() <= reported.observed_at <= now.timestamp()
            and reported.observed_at < min(reset, proof.valid_until).timestamp()
            and type(reported.debt_millineurons) is int
            and 0 <= reported.debt_millineurons < 2**53
            and type(reported.ceiling_breached) is bool):
        return reported
    return None


def _preview_request_capacity(route, receipt, *, now, deadline):
    # Legacy authenticated usage receipts omit the advisory snapshot. A supplied
    # snapshot must be exact and current; physical reservation remains fenced.
    reported = _current_reservations(receipt, now)
    if receipt.reservation_snapshot is not None and (reported is None or reported.ceiling_breached):
        return False
    return allows_request(route, receipt.projection, now=now, request_not_after=deadline,
        outstanding_local=0 if reported is None else reported.debt_millineurons,
        request_maximum=MODEL_RESERVATIONS[route.model])


async def _read_provider_thread(read):
    # Canceled discovery tasks must keep the reader quarantined until its real
    # blocking operation returns, so a timed-out account read cannot overlap.
    thread = asyncio.create_task(asyncio.to_thread(read))
    try:
        return await asyncio.shield(thread)
    except asyncio.CancelledError:
        try:
            await asyncio.shield(thread)
        except Exception:
            pass
        raise


class NativeComposition:
    def __init__(self, remote, path, *, codex_metadata=None, managed_codex=None, openrouter_text=None):
        from .managed_codex import ManagedCodexBinding
        from .stock_codex import StockCodexBinding
        require(managed_codex is None or type(managed_codex) in (ManagedCodexBinding, StockCodexBinding),
                'authority_managed_codex_binding')
        self.managed_codex = managed_codex
        require(codex_metadata is None or type(codex_metadata) is CodexMetadataBinding,
                'authority_codex_metadata_binding')
        self.remote, self.path = remote, Path(path)
        # An installed owner provides the exact wire pin and its existing
        # same-account discovery adapter together. Diagnostics supply neither.
        self._openrouter_text = None
        if openrouter_text is not None:
            route, adapter = openrouter_text
            require(type(route) is dict and type(adapter) is Adapter
                    and route.get('provider') == 'openrouter'
                    and route.get('model') == 'baidu/ernie-5.5-flash-preview:free'
                    and route.get('upstream') == 'baidu'
                    and adapter.route.provider == 'openrouter' and adapter.route.client == 'opencode'
                    and adapter.route.model == route['model']
                    and adapter.route.credential_epoch_sha256 == route.get('credentialEpoch')
                    and adapter.route.account_sha256 == digest({'provider': 'openrouter',
                                                               'account': route.get('account')})
                    and adapter.route.adapter_route_sha256 == digest(route),
                    'authority_openrouter_scheduler_binding')
            self._openrouter_text = (decode(wire(route)), adapter)
        self._codex_metadata = codex_metadata
        self._running = ContextVar('shared_native_effect_assignment', default=None)
        self._managed_codex_reservation = ContextVar('native_stock_codex_dispatch_reservation', default=None)
        self._review_checkpoint_context = ContextVar('native_review_checkpoint_owner', default=None)
        self._slot = ContextVar('native_original_linear_effect', default=None)
        self._recipient_execution = ContextVar('native_recipient_first_entry', default=None)
        self._fresh_assessment = ContextVar('native_fresh_assessment_result', default=None)
        self._admin_assessment = ContextVar('native_admin_assessment', default=None)
        self._verified_assessment_report_sink = None
        self._successor_native_worker_qualified = False
        self._successor_stage_qualification = None
        self._successor_settlement_qualified = False
        self._advancing_assessment = ContextVar('marked_assessment_native_transition', default=None)
        self._seen_fences = {}
        self._renew_after = {}
        self._private_postimages = {}
        self._receiving_after = {}
        self.remote.retain_intent = self.retain_intent
        self._provider_discovery = None
        self._prepare_marked_reviews = None
        self._source_free_terminal = None
        # These are deliberately process-local references. They are not a
        # recovery ledger: after a Native restart there is no hydrated result
        # to hand to another role until the normal lifecycle observes it again.
        self._ordinary_completion_lock = RLock()
        self._ordinary_completion_candidates = {}
        self._ordinary_completion_recovery_enabled = False
        self._ordinary_native_broker = None
        # A separately enrolled Pool-owner preparation adapter may consume a
        # live no-write completion.  It is process-local and keyed to the
        # actual native owner; remote callers never provide a workspace path
        # or select this callback.
        self._ordinary_review_preparers = {}
        self._ordinary_pool_review_preparer = None
        self._normal_deliveries = {}
        self._normal_delivery_lock = RLock()
        self._normal_delivery_reader = None
        self._normal_delivery_restore_tasks = {}
        self._writable_author_runtime = None

    def installation(self):
        record = protected_record(self.path)
        require(_authority_transport_matches(record, self.remote.transport)
                and record['native_identity'] == asdict(self.remote.identity)
                and record.get('quota_issuer') == (asdict(self.remote.quota_issuer)
                                                   if self.remote.quota_issuer is not None else None)
                and record['route'] == (asdict(self.remote.route) if self.remote.route is not None else None)
                and record.get('reviewer_route') == (asdict(self.remote.routes['UIF']) if 'UIF' in self.remote.routes else None)
                and record['workspace_id'] == self.remote.workspace_id
                and record['project_id'] == self.remote.project_id
                and record['repository_id'] == self.remote.repository_id
                and record.get('atomic_claim_renewal', False)
                    is getattr(self.remote, 'atomic_claim_renewal', False),
                'authority_installation_changed')
        if 'assignments' not in record:
            return record
        from .native_provisioned_assignments import AssignmentView, owner_record_ids
        from .ordinary_provisioning import PROVISIONING_ROOT
        # The owner reader independently verifies native identity, live epoch,
        # installation, source/project scope and the no-write plan. Assignment
        # visibility does not establish provider readiness: the exact selected
        # sender still verifies its own capability and allowance at invocation.
        def lookup(issue, prefilter=None):
            return self._provisioned_record(issue, record['coordinator_epoch'],
                                            record['workspace_id'], prefilter=prefilter)
        record['assignments'] = AssignmentView(record['assignments'], lookup,
                                                lambda: owner_record_ids(PROVISIONING_ROOT))
        if self._normal_deliveries:
            from ..stokowski_normal_delivery_native import assignment_data
            updated = dict(record['assignments'])
            with self._normal_delivery_lock:
                retained_ids = tuple(self._normal_deliveries)
            for issue_id in retained_ids:
                retained = assignment_data(self, issue_id)
                if retained is not None:
                    updated[issue_id] = retained
            record = {**record, 'assignments': AssignmentView(updated, lookup,
                                             lambda: owner_record_ids(PROVISIONING_ROOT))}
        return record

    def install_normal_delivery(self, owner, issue, attempt, proof):
        from ..stokowski_normal_delivery_native import install
        return install(self, owner, issue, attempt, proof)

    def restore_normal_delivery(self, owner, issue, proof):
        from ..stokowski_normal_delivery_native import install
        return install(self, owner, issue, None, proof)

    def install_normal_delivery_reader(self, reader):
        require(callable(reader) and not asyncio.iscoroutinefunction(reader)
                and not asyncio.iscoroutinefunction(getattr(reader, '__call__', None))
                and self._normal_delivery_reader in (None, reader),
                'normal_delivery_reader_binding')
        self._normal_delivery_reader = reader

    def install_writable_author_runtime(self, runtime):
        """Enroll the existing owner's exact-original reader, never a local grant map."""
        from ..stokowski_writable_author_runtime import WritableAuthorRuntime
        require(type(runtime) is WritableAuthorRuntime
                and callable(runtime.resolve_author_admission)
                and not asyncio.iscoroutinefunction(runtime.resolve_author_admission)
                and not asyncio.iscoroutinefunction(getattr(runtime.resolve_author_admission, '__call__', None))
                and (self._writable_author_runtime is None or self._writable_author_runtime is runtime),
                'authority_writable_author_runtime_binding')
        observe = getattr(runtime, 'observe_author_workspace', None)
        require(observe is None or (callable(observe) and not asyncio.iscoroutinefunction(observe)
                and not asyncio.iscoroutinefunction(getattr(observe, '__call__', None))),
                'authority_writable_author_runtime_binding')
        retirement = getattr(runtime, 'read_author_retirement', None)
        require(retirement is None or (callable(retirement)
                and not asyncio.iscoroutinefunction(retirement)
                and not asyncio.iscoroutinefunction(getattr(retirement, '__call__', None))),
                'authority_writable_author_runtime_binding')
        self._writable_author_runtime = runtime

    def read_author_retirement(self, claim):
        """Forward an authenticated current claim to its enrolled archive reader.

        The optional owner port authenticates the actual prior closed original.
        This accessor creates no retirement, claim, file or operation identity.
        """
        runtime = self._writable_author_runtime
        reader = getattr(runtime, 'read_author_retirement', None)
        if (not callable(reader) or type(claim) is not NativeClaim
                or self.remote.verify_claim(self.remote.identity, claim) is not True
                or claim.lease.expires_at <= self.remote.clock().timestamp()):
            return None
        return reader(claim)

    def resolve_writable_author_admission(self, claim):
        """Read enrolled retained custody for an already authenticated same-role claim.

        This is not fresh admission or a claim observer. Callers still verify
        their current Native task/stage and effective authority at use.
        """
        runtime = self._writable_author_runtime
        if (runtime is None or type(claim) is not NativeClaim
                or self.remote.verify_claim(self.remote.identity, claim) is not True
                or claim.lease.expires_at <= self.remote.clock().timestamp()):
            return None
        return runtime.resolve_author_admission(claim)

    def observe_writable_author_workspace(self, claim, original_assignment=None):
        """Read enrolled original placement after an authenticated current claim.

        A cold normal-delivery caller supplies its independently verified Author
        assignment. That query must still match the protected owner's reader;
        it is never substituted for a current or newly issued Author claim.
        """
        runtime = self._writable_author_runtime
        if (runtime is None or type(claim) is not NativeClaim
                or self.remote.verify_claim(self.remote.identity, claim) is not True
                or claim.lease.expires_at <= self.remote.clock().timestamp()):
            return None
        observe = getattr(runtime, 'observe_author_workspace', None)
        return None if not callable(observe) else observe(claim, original_assignment)

    def _writable_author_assignment(self, project, issue_id, scope_sha, installation):
        """Resolve only the enrolled writable original inherited by this Native task."""
        from ..stokowski_writable_native_admission import WritableNativeAuthorAdmission
        runtime, pair = self._writable_author_runtime, self._running.get()
        if runtime is None or pair is None:
            return None
        grant, original = pair
        if (type(grant) is not NativeAssignment or type(original) is not NativeClaim
                or (original.project, grant.scope.key.issue_id, grant.scope_sha256)
                    != (project, issue_id, scope_sha)):
            return None
        require(len(grant.attempts) == 1 and grant.attempts[0] == original.attempt_id
                and grant.first_intent_sha256 is None
                and grant.expected_coordinator_epoch == installation['coordinator_epoch']
                and grant.scope.key.workspace_id == installation['workspace_id'],
                'authority_writable_author_original_changed')
        if grant.previous is None:
            require(grant.previous_completion_sha256 is None, 'authority_writable_author_original_changed')
            pinned_sha(grant.expected_grant_sha256)
        else:
            from ..effect_authority import Lease
            require(type(grant.previous) is Lease and grant.expected_grant_sha256 is None
                    and grant.previous.fence.scope.key.claim_identity == grant.scope.key.claim_identity
                    and original.lease.fence.generation == grant.previous.fence.generation + 1
                    and original.lease.fence.lease_id != grant.previous.fence.lease_id,
                    'authority_writable_author_original_changed')
            pinned_sha(grant.previous_completion_sha256)
        claim = self.remote.read_claim(project, original.attempt_id, True)
        require(type(claim) is NativeClaim and self.remote.verify_claim(self.remote.identity, claim) is True
                and (claim.project, claim.attempt_id, claim.lease.fence)
                    == (original.project, original.attempt_id, original.lease.fence)
                and claim.lease.fence.scope == grant.scope and claim.lease.fence.source == grant.source
                and claim.lease.fence.coordinator_epoch == grant.expected_coordinator_epoch
                and claim.lease.expires_at > self.remote.clock().timestamp(),
                'authority_writable_author_claim_changed')
        admission = self.resolve_writable_author_admission(claim)
        require(type(admission) is WritableNativeAuthorAdmission
                and admission.project == project and admission.assignment == grant,
                'authority_writable_author_original_unverified')
        # The existing assignment observer authenticates the effective source,
        # reconstruction, attempt and epoch. The enrolled retained decision
        # above supplies the exact protected grant pin and workspace original.
        observed = self.remote.observe_native_assignment(grant, original.attempt_id)
        require(type(observed) is dict and set(observed) == {
                    'authority', 'installation_sha256', 'coordinator_epoch', 'state'}
                and observed['authority'] == asdict(self.remote.identity)
                and type(observed['coordinator_epoch']) is int
                and observed['coordinator_epoch'] == grant.expected_coordinator_epoch
                and observed['state'] == 'owned', 'authority_writable_author_original_changed')
        pinned_sha(observed['installation_sha256'])
        return grant

    def request_normal_delivery_restore(self, owner, issue, scope_sha256):
        """Read an existing Control original off-loop; never admit fresh work."""
        reader = self._normal_delivery_reader
        if reader is None or issue.id in self._normal_deliveries:
            return False
        key = (owner, issue.id, pinned_sha(scope_sha256))
        if key in self._normal_delivery_restore_tasks:
            return True
        configured = getattr(getattr(getattr(owner, 'cfg', None), 'agent', None),
                             'max_concurrent_agents', 1)
        maximum = min(64, configured) if type(configured) is int and configured > 0 else 1
        if len(self._normal_delivery_restore_tasks) >= maximum:
            return False
        if owner.pool is None or owner.pool.is_paused(owner.project_name):
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False

        async def restore():
            try:
                proof = await asyncio.to_thread(reader, owner, issue, scope_sha256)
                require(proof is not None and self.normal_delivery_proof(issue.id) == proof,
                        'normal_delivery_restore_unconfirmed')
                wake = getattr(owner, '_uif_request_refill', None)
                if callable(wake) and owner.pool is not None and not owner.pool.is_paused(owner.project_name):
                    wake()
            except (Hold, OSError, ValueError, KeyError, TypeError, RuntimeError):
                # Absence/uncertainty holds this retained unit. The ordinary
                # scanner and other projects keep their existing scheduling.
                return
            finally:
                self._normal_delivery_restore_tasks.pop(key, None)

        self._normal_delivery_restore_tasks[key] = loop.create_task(restore())
        return True

    def normal_delivery_proof(self, issue_id):
        from ..stokowski_normal_delivery_native import lookup
        entry = lookup(self, issue_id)
        return entry[0] if entry is not None else None

    def authority_attempt_id(self, owner, issue, attempt):
        normal = self.normal_delivery_proof(issue.id)
        if normal is None:
            return attempt.session_id
        selected = dict(normal.stage_attempts).get(attempt.state_name)
        record = getattr(attempt, 'settlement_record', None)
        observed = getattr(attempt, 'native_authority_attempt_id', None)
        if observed is None and type(record) is dict:
            require(record.get('normal_delivery_control_request_id') == normal.control_request_id
                    and record.get('normal_delivery_receipt_sha256') == normal.receipt_sha256,
                    'normal_delivery_stage_original_changed')
            observed = record.get('normal_delivery_authority_attempt_id')
        require(type(selected) is str and observed == selected
                and owner.running.get(issue.id) is attempt,
                'normal_delivery_stage_original_changed')
        return selected

    def original_lease(self, grant):
        normal = self.normal_delivery_proof(grant.scope.key.issue_id)
        if normal is not None:
            from ..stokowski_normal_delivery_native import lookup
            lookup(self, grant.scope.key.issue_id)
            require(normal.assignment == grant, 'normal_delivery_original_changed')
            # Expanded role admission must never alter the fingerprint of the
            # already committed first claim, including its original grant pin.
            original = self._normal_deliveries[grant.scope.key.issue_id][2].assignment
            return self.remote.original_lease(original)
        return self.remote.original_lease(grant)

    @staticmethod
    def _is_assess_only_record(value):
        if value is None or value['project'] != 'UIF':
            return False
        stages = value['admissions']
        return (set(stages) == {'assess'} and stages['assess']['read_paths'] == []
                and stages['assess']['write_roots'] == [])

    def _provisioned_record(self, issue_id, epoch, workspace_id, *, prefilter=None):
        from .native_provisioned_assignments import owner_record
        from .ordinary_provisioning import PROVISIONING_LIMIT, PROVISIONING_ROOT, PROVISIONING_SCHEMA
        selected = owner_record(PROVISIONING_ROOT, issue_id, schema=PROVISIONING_SCHEMA,
            limit=PROVISIONING_LIMIT, identity=self.remote.identity, epoch=epoch,
            workspace_id=workspace_id, status=self.remote.status, prefilter=prefilter)
        if selected is None:
            return None
        try:
            source = SourcePin(**selected['assignment']['source'])
            scope = self.remote.project_scope(selected['project'], issue_id, source)
            if asdict(scope) != selected['scope']:
                return None
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            return None
        return selected

    def ordinary_admissions(self, project, issue_id, scope_sha):
        from ..stokowski_normal_delivery_native import admissions
        try:
            continuation = admissions(self, project, issue_id, scope_sha)
        except (Hold, OSError, ValueError, KeyError, TypeError, RuntimeError):
            if issue_id in self._normal_deliveries:
                return {}  # This exact retained proof is held; peers may still poll.
            raise
        if continuation is not None:
            return continuation
        record = self.installation()
        if 'assignments' not in record or issue_id in record['assignments']:
            return {}  # The already commissioned static original wins.
        selected = self._provisioned_record(issue_id, record['coordinator_epoch'], record['workspace_id'])
        if (selected is None or selected['project'] != project
                or selected['assignment']['scope_sha256'] != scope_sha):
            return {}
        return selected['admissions']

    def assess_only_admission(self, project, issue_id, scope_sha):
        """Select only the protected, non-standing UIF admin admission."""
        if project != 'UIF':
            return None
        stages = self.ordinary_admissions(project, issue_id, scope_sha)
        record = stages.get('assess') if set(stages) == {'assess'} else None
        if not record or record.get('read_paths') or record.get('write_roots'):
            return None
        return record

    def bound_assess_only(self, owner, issue, attempt):
        pair = self._running.get()
        if (pair is None or owner.project_name != 'UIF' or attempt is None
                or attempt.state_name != 'assess' or owner.running.get(issue.id) is not attempt):
            return None
        grant, original = pair
        if grant.scope.key.issue_id != issue.id or grant.attempts != (original.attempt_id,):
            return None
        record = self.assess_only_admission(owner.project_name, issue.id, grant.scope_sha256)
        return pair if record and record['attempt'] == original.attempt_id else None

    def retained_ordinary_claim_hold_probe(self, project, issue_id, scope_sha):
        """Return the exact retained-claim observer only for a local dynamic leaf.

        This is deliberately only a cheap filesystem prefilter.  It performs
        no authority read and gives polling no positive evidence: the returned
        callback still validates the canonical protected record, retained
        same-original marker, and authenticated negative claim response.
        """
        from .native_provisioned_assignments import _uuid
        from .ordinary_provisioning import PROVISIONING_ROOT

        if (type(project) is not str or type(issue_id) is not str or type(scope_sha) is not str
                or not _uuid(issue_id)):
            return None
        try:
            leaf = PROVISIONING_ROOT / (issue_id + '.json')
            info = leaf.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
                return None
        except OSError:
            return None
        return lambda: self.observe_retained_ordinary_claim_hold(project, issue_id, scope_sha)

    def _retained_ordinary_claim_hold_inputs(self, project, issue_id, scope_sha):
        """Read one retained dynamic ordinary start marker without authority I/O."""
        from .native_provisioned_assignments import _read, _uuid, verify_record
        from .ordinary_provisioning import PROVISIONING_LIMIT, PROVISIONING_ROOT, PROVISIONING_SCHEMA
        from .stock_codex import StockCodexBinding

        require(_uuid(issue_id) and type(project) is str and type(scope_sha) is str,
                'authority_retained_ordinary_identity')
        require(type(self.managed_codex) is StockCodexBinding, 'authority_retained_ordinary_profile')
        installation = self.installation()
        assignments = installation['assignments']
        # AssignmentView's normal lookup may load a dynamic record.  This is
        # a strict static-membership check: an already commissioned static
        # path never qualifies for this historical observation.
        require(not dict.__contains__(assignments, issue_id), 'authority_retained_ordinary_static')
        raw = _read(PROVISIONING_ROOT / (issue_id + '.json'), PROVISIONING_LIMIT)
        record = verify_record(raw, issue_id, schema=PROVISIONING_SCHEMA,
                               limit=PROVISIONING_LIMIT, identity=self.remote.identity,
                               epoch=installation['coordinator_epoch'],
                               workspace_id=installation['workspace_id'])
        data = record['assignment']
        require(record['project'] == project and data['project'] == project
                and data['scope_sha256'] == scope_sha, 'authority_retained_ordinary_scope')
        scope = Scope(record['scope']['repository_id'], LinearKey.from_record(record['scope']['key']))
        source = SourcePin(**data['source'])
        grant = NativeAssignment(scope, source, data['reconstruction_sha256'], scope_sha,
                                 installation['coordinator_epoch'], tuple(data['attempts']))
        binding = data['workspace_binding']
        path = Path(binding['path'])
        info = path.lstat()
        require(path.resolve(strict=True) == path and stat.S_ISDIR(info.st_mode)
                and stat.S_IMODE(info.st_mode) == 0o700 and info.st_uid == os.geteuid()
                and (info.st_dev, info.st_ino) == (binding['device'], binding['inode']),
                'authority_retained_ordinary_workspace')
        original_id = grant.claim(self.remote.identity).request_id
        directory = path / '.git/uif-original-effects'
        with _handoff_directory(directory) as fd:
            marker_raw = _retained_handoff_bytes(fd, original_id + '.ordinary-start', 8192)
        marker = decode(marker_raw, limit=8192)
        require(marker_raw == wire(marker) and type(marker) is dict and marker.keys() == {
                    'schema', 'fence', 'attempt_id', 'state', 'run'}, 'authority_retained_ordinary_marker')
        fence = ClaimFence(Scope(marker['fence']['scope']['repository_id'],
                                 LinearKey.from_record(marker['fence']['scope']['key'])),
                           SourcePin(**marker['fence']['source']), marker['fence']['owner_session'],
                           marker['fence']['coordinator_epoch'], marker['fence']['generation'],
                           marker['fence']['lease_id'], marker['fence']['authority_id'],
                           marker['fence']['deployment_sha256'], marker['fence']['policy_sha256'])
        require(asdict(fence) == marker['fence'] and marker['schema'] == 'uif.native-ordinary-start/1'
                and marker['attempt_id'] == grant.attempts[0] and marker['state'] == 'investigate'
                and type(marker['run']) is int and marker['run'] > 0
                and fence.scope == grant.scope and fence.source == grant.source
                and fence.owner_session == self.remote.identity.session_id
                and fence.coordinator_epoch == grant.expected_coordinator_epoch
                and (fence.authority_id, fence.deployment_sha256, fence.policy_sha256) ==
                    (self.remote.identity.authority_id, self.remote.identity.deployment_sha256,
                     self.remote.identity.policy_sha256), 'authority_retained_ordinary_marker')
        return raw, marker_raw

    def observe_retained_ordinary_claim_hold(self, project, issue_id, scope_sha):
        """Return true only for one revalidated authenticated historical hold.

        This observer is read-only and fail-closed.  It neither reconstructs a
        claim nor reuses a positive reply; the sole successful outcome is the
        authority's exact typed historical refusal for this issue-id lookup.
        """
        try:
            before = self._retained_ordinary_claim_hold_inputs(project, issue_id, scope_sha)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            return False
        try:
            self.remote.read_claim(project, issue_id, False)
        except HistoricalClaimRequired:
            pass
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            return False
        else:
            return False
        try:
            return self._retained_ordinary_claim_hold_inputs(project, issue_id, scope_sha) == before
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            return False

    def startup(self, unit, stage):
        """Fresh TLS receipt for one exact launcher challenge, never a lease."""
        return _mounted_startup_receipt(self.installation(), self.remote.identity,
                                        self.remote.transport, self.remote.clock, unit, stage)

    def startup_arguments(self):
        return _mounted_startup_arguments(self.installation(), self.remote.identity,
                                          self.remote.clock, self.startup)

    def assignment(self, project, issue_id, scope_sha):
        installation = self.installation()
        selected = self._ordinary_assignment(project, issue_id, scope_sha, installation)
        if issue_id in self._normal_deliveries:
            return selected  # A held/expanded continuation cannot fall back to Author.
        pair = self._running.get()
        if selected is not None and (pair is None or selected == pair[0]):
            return selected
        writable = self._writable_author_assignment(project, issue_id, scope_sha, installation)
        return writable if writable is not None else selected

    def _ordinary_assignment(self, project, issue_id, scope_sha, installation):
        try:
            continuation = self.normal_delivery_proof(issue_id)
        except (Hold, OSError, ValueError, KeyError, TypeError, RuntimeError):
            if issue_id in self._normal_deliveries:
                return None
            raise
        if continuation is not None:
            require(continuation.claim.project == project
                    and continuation.assignment.scope_sha256 == scope_sha,
                    'normal_delivery_scope_changed')
            return continuation.assignment
        data = installation['assignments'].get(issue_id)
        if data is None or data.get('project', 'OffMenu') != project or data['scope_sha256'] != scope_sha:
            return None
        dynamic = issue_id not in installation['assignments']
        selected = self._provisioned_record(issue_id, installation['coordinator_epoch'],
                                            installation['workspace_id']) if dynamic else None
        if dynamic and (selected is None or selected['assignment'] != data):
            return None
        if project != 'OffMenu':
            from .stock_codex import StockCodexBinding
            if ((not dynamic and type(self.managed_codex) is not StockCodexBinding)
                    or self.remote.routes
                    or any(key in data for key in ('fresh_assessment', 'recipient_original',
                                                   'source_overlays', 'publisher', 'publisher_target'))
                    or data.get('review_of')):
                return None
        if 'recipient_original' in data or 'original_transition' in data.get('workspace_binding', {}):
            # Initial-claim dispatch and its local journal use a different original.
            return None
        grant = self._assignment_grant(issue_id, scope_sha, installation, data)
        if dynamic:
            from dataclasses import replace
            grant = replace(grant, expected_grant_sha256=selected['grant_sha256'])
        return grant

    def observe_candidate_assignment(self, project, issue, scope_sha, attempt):
        """Explicit release diagnostic, not a selector or a source of grants."""
        # The candidate is only a query key. Local installation evidence supplies
        # project, workspace, source, epoch and attempt.
        installation = self.installation()
        item = installation['assignments'].get(issue.id)
        if item is None or item.get('project', 'OffMenu') != project:
            return {'state': 'missing_verified_assignment'}
        if item['scope_sha256'] != scope_sha or attempt not in item['attempts']:
            return {'state': 'assignment_mismatch'}
        grant = self._ordinary_assignment(project, issue.id, scope_sha, installation)
        if grant is None or grant.first_intent_sha256 is not None:
            return {'state': 'requires_original_reconciliation'}
        return self.remote.observe_native_assignment(grant, attempt)

    def _assignment_grant(self, issue_id, scope_sha, installation, data):
        source = SourcePin(**data['source'])
        project = data.get('project', 'OffMenu')
        if project == 'OffMenu':
            key = LinearKey(self.remote.workspace_id, self.remote.project_id, issue_id)
            scope = Scope(self.remote.repository_id, key)
        else:
            scope = self.remote.project_scope(project, issue_id, source)
        mark = data.get('fresh_assessment')
        if 'fresh_assessment' in data:
            require(type(mark) is dict and mark.keys() == {'attempt_id', 'first_intent_sha256'}
                    and data['attempts'] and mark['attempt_id'] == data['attempts'][0],
                    'authority_dispatch_installation_scope')
            pinned_sha(mark['first_intent_sha256'])
        return NativeAssignment(scope, source,
             data['reconstruction_sha256'], scope_sha, installation['coordinator_epoch'], tuple(data['attempts']),
             _lease(data['previous']) if data.get('previous') else None, data.get('previous_completion_sha256'),
             mark['first_intent_sha256'] if mark is not None else None)

    def observe_unstarted_assignment(self, owner, issue, scope_sha):
        """Verify the installed recipient's clean pre-dispatch workspace and original."""
        return self._recipient_workspace(owner, issue, scope_sha)[0]

    def _recipient_workspace(self, owner, issue, scope_sha, *, for_entry=False):
        require(owner.project_name == 'OffMenu', 'authority_recovery_workspace_project')
        installation = self.installation()
        data = installation['assignments'].get(issue.id)
        require(type(data) is dict and data.get('scope_sha256') == scope_sha
                and 'recipient_original' in data, 'authority_recovery_workspace_assignment')
        grant = self._assignment_grant(issue.id, scope_sha, installation, data)
        binding = data['workspace_binding']
        require(type(binding) is dict and binding.keys() == {'original_transition', 'path', 'device', 'inode'}
                and type(binding['original_transition']) is dict, 'authority_recovery_workspace_transition')
        require(type(issue.identifier) is str and issue.identifier not in ('', '.', '..')
                and Path(issue.identifier).name == issue.identifier, 'authority_isolated_claim_workspace')
        root = owner.cfg.workspace.resolved_root().resolve(strict=True)
        path = root / issue.identifier
        require(root == Path(installation['workspace_root']) and path.parent == root and path == Path(binding['path']),
                'authority_isolated_claim_workspace')
        observed = observe_clean_assignment_workspace(path, grant.source, data['git_config_sha256'])
        require(observed == {**{k: binding[k] for k in ('path', 'device', 'inode')},
                'git_config_sha256': data['git_config_sha256'], 'prepared_tree_sha256': data['prepared_tree_sha256']},
                'authority_recovery_workspace_changed')
        marker = digest(binding['original_transition']) + '.recipient-entry' if for_entry else None
        _require_unstarted_recipient_journals(path, marker)
        current = self.remote._observe_unstarted_binding(grant, data['recipient_original'],
                        workspace_transition=binding['original_transition'])
        latest = self.installation()
        require(latest['coordinator_epoch'] == installation['coordinator_epoch']
                and latest['workspace_root'] == installation['workspace_root']
                and latest['assignments'].get(issue.id) == data
                and observe_clean_assignment_workspace(path, grant.source, data['git_config_sha256']) == observed
                and self.remote.clock().timestamp() < current.lease.expires_at,
                'authority_recovery_workspace_assignment_changed')
        _require_unstarted_recipient_journals(path, marker)
        return current, grant, binding, digest(data)

    def recipient_assignment(self, owner, issue, scope_sha, stage, run):
        if owner.project_name != 'OffMenu':
            return None
        item = self.installation()['assignments'].get(issue.id)
        if item is None:
            return None
        binding = item.get('workspace_binding')
        if 'recipient_original' not in item and not (isinstance(binding, dict) and 'original_transition' in binding):
            return None
        require(self._verified_assessment_report_sink is not None, 'authority_assessment_native_report_sink')
        require(stage == 'assess' and owner._issue_current_state.get(issue.id) == stage
                and type(run) is int and run > 0 and run == owner._issue_state_runs.get(issue.id, 1),
                'authority_recovery_selected_stage')
        from .recipient_entry import recipient_entry_body
        claim, grant, binding, _ = self._recipient_workspace(owner, issue, scope_sha)
        expected = 'cf-intake-' + intake_identity('OffMenu', issue.id, scope_sha, run) + '-' + stage
        require(claim.attempt_id == grant.attempts[0] == expected, 'authority_recovery_selected_attempt')
        observed = self.remote.transport.observe_recipient_entry(recipient_entry_body(claim, binding['original_transition']))
        require(not observed, 'authority_recovery_entry_already_attempted')
        return claim

    def recipient_task_active(self, issue_id, attempt_id):
        permit = self._recipient_execution.get()
        if permit is None:
            return False
        permit.require_actor(owner_only=True)
        require(permit.claim.attempt_id == attempt_id and permit.claim.lease.fence.scope.key.issue_id == issue_id,
                'authority_recovery_native_attempt')
        return True

    def recipient_workspace_for_prologue(self, owner, issue, scope_sha, attempt):
        require(self.recipient_task_active(issue.id, attempt.session_id)
                and owner.running.get(issue.id) is attempt, 'authority_recovery_native_owner')
        claim, _, binding, _ = self._recipient_workspace(owner, issue, scope_sha, for_entry=True)
        permit = self._recipient_execution.get()
        require(claim.lease.fence == permit.claim.lease.fence and claim.attempt_id == permit.claim.attempt_id,
                'authority_recovery_selected_original_changed')
        return Path(binding['path'])

    def verify_recipient_workspace(self, owner, issue, scope_sha, attempt_id):
        require(self.recipient_task_active(issue.id, attempt_id), 'authority_recovery_native_owner')
        permit = self._recipient_execution.get()
        grant, _ = self._running.get()
        require(owner.project_name == 'OffMenu' and owner.running[issue.id].session_id == attempt_id
                and grant.scope_sha256 == scope_sha, 'authority_recovery_workspace_assignment')
        self.current(issue.id)
        item = self.installation()['assignments'][issue.id]
        path = Path(item['workspace_binding']['path'])
        require(path == owner.cfg.workspace.resolved_root().resolve(strict=True) / issue.identifier,
                'authority_recovery_workspace_changed')
        env = _clean_git_environment()
        _verify_source_checkout(path, grant.source, item['git_config_sha256'], git_env=env)
        _verify_fresh_tree(path, grant.source.head, git_env=env)
        permit.require_actor(owner_only=True)
        return path

    def prepare_recipient_turn_thread(self, bound_turn, require_turn_thread):
        permit = self._recipient_execution.get()
        require(permit is not None, 'authority_recovery_native_owner')
        return permit.prepare_thread('turn', bound_turn, require_turn_thread)

    def recipient_first_entry(self, owner, issue, scope_sha, attempt, *, expected=None):
        """Staged adapter for an already-selected native task under its original handoff."""
        from .recipient_entry import recipient_first_entry
        return recipient_first_entry(self, owner, issue, scope_sha, attempt, expected=expected)

    def _successor_inputs(self, owner, issue, scope, run):
        from .fresh_assessment_terminal import observe_consumed_fresh_assessment_successor, verify_retained_successor_cas
        require(self._successor_native_worker_qualified and callable(self._successor_stage_qualification)
                and self._successor_stage_qualification(owner, issue, run) is True,
                'authority_successor_worker_unqualified')
        grant = self.assignment(owner.project_name, issue.id, scope)
        require(grant is not None and grant.first_intent_sha256 is not None,
                'assessment_successor_grant')
        advance = observe_consumed_fresh_assessment_successor(self, issue, run, scope)
        current = self.remote.read_claim('OffMenu', advance['attempt_id'], True)
        require(current is not None and current.lease.fence == _lease(advance['current']).fence
                and self.remote.clock().timestamp() < current.lease.expires_at,
                'assessment_successor_not_current')
        path = self.verify_workspace(owner, issue, grant)
        verify_retained_successor_cas(path / '.git/uif-original-effects', advance)
        self._verify_successor_checkpoint(path, grant, current, advance)
        _verify_fresh_tree(path, grant.source.head, git_env=_clean_git_environment())
        return grant, current, path, advance

    def _verify_successor_checkpoint(self, path, grant, claim, advance):
        from .fresh_assessment_terminal import _saved_native_settlement, completed_successor_workspace
        saved = _saved_native_settlement(path)
        require(saved.get('phase') == 'complete' and saved.get('report_posted') is True
                and saved.get('attempted') is True and saved.get('event') == 'complete'
                and saved.get('target') == 'investigate' and saved.get('state') == 'assess'
                and saved.get('issue_id') == grant.scope.key.issue_id and saved.get('scope_sha256') == grant.scope_sha256
                and saved.get('session_id') == advance['expected_attempt_id'], 'authority_successor_completed_workspace_changed')
        directory = path / '.git/uif-original-effects'
        name = advance['request_id'] + '.successor-workspace'
        with _handoff_directory(directory) as fd:
            try:
                raw = _retained_handoff_bytes(fd, name, 8192)
            except FileNotFoundError:
                if not completed_successor_workspace(path, fd, advance):
                    self._first_workspace(path, grant, claim)
                return
        require(decode(raw, limit=8192) == {'advance': advance, 'workspace_sha256': workspace_recovery_digest(path)},
                'authority_successor_workspace_changed')

    def successor_assignment(self, owner, issue, scope_sha, stage, run):
        if owner.project_name != 'OffMenu' or stage != 'investigate':
            return None
        item = self.installation()['assignments'].get(issue.id)
        if item is None or 'fresh_assessment' not in item:
            return None
        _, current, path, advance = self._successor_inputs(owner, issue, scope_sha, run)
        marker = advance['request_id'] + '.successor-entry'
        with _handoff_directory(path / '.git/uif-original-effects') as fd:
            try:
                os.stat(marker, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise Hold('authority_successor_entry_already_attempted')
        require(not self.remote.transport.observe_successor_entry({'current': asdict(current.lease),
                'advance': advance}), 'authority_successor_entry_already_attempted')
        return current

    @contextmanager
    def successor_first_entry(self, owner, issue, scope_sha, attempt, *, expected):
        from .fresh_assessment_terminal import _retain_first_request
        task = asyncio.current_task()
        run = owner._issue_state_runs.get(issue.id, 1)
        grant, claim, path, advance = self._successor_inputs(owner, issue, scope_sha, run)
        require(expected.attempt_id == claim.attempt_id and expected.lease.fence == claim.lease.fence,
                'authority_successor_selected_original')
        item_sha = digest(self.installation()['assignments'][issue.id])
        marker = advance['request_id'] + '.successor-entry'
        directory = path / '.git/uif-original-effects'

        def verify_owner(_path=None):
            require(isinstance(task, asyncio.Task) and not task.done() and not task.cancelling()
                    and owner.running.get(issue.id) is attempt and owner._tasks.get(issue.id) is task
                    and issue.id in owner.claimed and issue.id not in owner.completed
                    and issue.id not in owner._pending_gates and issue.id not in getattr(owner, '_terminal_observed', {})
                    and owner._issue_current_state.get(issue.id) == attempt.state_name == 'investigate'
                    and owner._issue_state_runs.get(issue.id, 1) == run and attempt.session_id == claim.attempt_id
                    and owner.pool is not None and not owner.pool.is_paused(owner.project_name),
                    'authority_successor_selected_task')
            installation = self.installation()
            item = installation['assignments'].get(issue.id)
            info = path.lstat()
            require(type(item) is dict and digest(item) == item_sha
                    and installation['coordinator_epoch'] == claim.lease.fence.coordinator_epoch
                    and path.parent == Path(installation['workspace_root']) == owner.cfg.workspace.resolved_root().resolve(strict=True)
                    and path.resolve(strict=True) == path and stat.S_ISDIR(info.st_mode)
                    and stat.S_IMODE(info.st_mode) == 0o700
                    and (info.st_dev, info.st_ino) == (item['workspace_binding']['device'], item['workspace_binding']['inode'])
                    and self.remote.clock().timestamp() < claim.lease.expires_at, 'authority_successor_workspace_changed')

        subject = {'schema': 'uif.marked-investigation-entry/1', 'advance': advance, 'run': run,
                   'assignment_sha256': item_sha, 'scope_sha256': scope_sha}
        verify_owner()
        created, saved = _retain_first_request(directory, marker, subject, verify_owner)
        require(saved == subject, 'authority_successor_entry_original_changed')
        body = {'current': asdict(claim.lease), 'advance': advance}
        if not created:
            self.remote.transport.observe_successor_entry(body)
            raise Hold('authority_successor_entry_already_attempted')
        with self.remote.transport._enter_journaled_successor(body, claim, self.remote.route, task, verify_owner) as permit:
            permit.workspace = path
            permit.advance = advance
            permit.run = run
            permit.workflow = owner._workflow_name_for(issue)
            active = self._recipient_execution.set(permit)
            pair = self._running.set((grant, claim))
            try:
                yield claim
            finally:
                self._running.reset(pair)
                self._recipient_execution.reset(active)

    def successor_task_active(self, issue_id, attempt_id):
        permit = self._recipient_execution.get()
        return bool(permit is not None and permit.stage == 'marked-investigation'
                    and self.recipient_task_active(issue_id, attempt_id))

    def verify_successor_workspace(self, owner, issue, scope, attempt_id):
        require(self.successor_task_active(issue.id, attempt_id), 'authority_successor_selected_task')
        return self.verify_recipient_workspace(owner, issue, scope, attempt_id)

    def successor_workspace_for_prologue(self, owner, issue, scope, attempt):
        path = self.verify_successor_workspace(owner, issue, scope, attempt.session_id)
        grant, claim = self._running.get()
        self._verify_successor_checkpoint(path, grant, claim, self._recipient_execution.get().advance)
        return path

    def prepare_successor_turn_thread(self, bound_turn, require_turn_thread):
        permit = self._recipient_execution.get()
        require(permit is not None and permit.stage == 'marked-investigation', 'authority_successor_selected_task')
        return permit.prepare_thread('turn', bound_turn, require_turn_thread)

    def successor_investigation_finisher(self, issue, record, run):
        attempt = record['attempt']
        require(self.successor_task_active(issue.id, attempt), 'authority_successor_selected_task')
        permit = self._recipient_execution.get()
        require(permit.run == run, 'authority_successor_selected_task')

        def finish(request_id, content):
            permit.require_actor('turn', delegate_only=True)
            require(permit.report is None and request_id == sha256(f'{attempt}:1'.encode()).hexdigest()
                    and type(content) is str and 0 < len(content.encode()) <= 64_000,
                    'authority_successor_provider_original')
            claim = self.current(issue.id)
            directory = permit.workspace / '.git/uif-original-effects'
            with _handoff_directory(directory) as fd:
                intent = decode(_retained_handoff_bytes(fd, request_id + '.json', 8192), limit=8192)
            require(intent['operation']['fence'] == asdict(claim.lease.fence)
                    and intent['operation']['original_id'] == request_id and intent['attempt_id'] == attempt
                    and intent['route'] == asdict(permit.route), 'authority_successor_provider_original')
            op = Operation(claim.lease.fence, request_id, intent['operation']['payload_sha256'])
            response = self.remote.provider_result(op)
            raw = response.read(256 * 1024 + 1)
            reply = decode(raw, limit=256 * 1024)
            choices = reply.get('choices')
            require(type(choices) is list and len(choices) == 1 and type(choices[0]) is dict
                    and type(choices[0].get('message')) is dict and not choices[0]['message'].get('tool_calls')
                    and choices[0]['message'].get('content') == content, 'authority_successor_provider_result')
            current = self.current(issue.id)
            require(current.lease.fence == claim.lease.fence and current.attempt_id == attempt,
                    'assessment_successor_not_current')
            pinned_sha(response.receipt_sha256)
            _retain_handoff_original(directory, request_id + '.investigation-result', wire({
                'operation': asdict(op), 'attempt_id': attempt, 'provider_receipt_sha256': response.receipt_sha256,
                'result_sha256': sha256(raw).hexdigest(), 'content_sha256': sha256(content.encode()).hexdigest()
            }), 8192)
            from .investigation_report import render_investigation_report
            rendered = render_investigation_report(content.encode(), issue=issue, run=run,
                scope_sha256=self._running.get()[0].scope_sha256, attempt_id=attempt)
            permit.report = _VerifiedAssessmentReport(run, content.encode(), rendered)
        return finish

    def _successor_report_original(self, fence, attempt_id, issue, run, scope_sha256, workspace, *, include_original=False):
        """Recover only the existing report receipt from its original provider result."""
        from .investigation_report import render_investigation_report
        require(type(fence) is ClaimFence and fence.scope.key.issue_id == issue.id,
                'authority_successor_report_recovery_binding')
        original_id = sha256(f'{attempt_id}:1'.encode()).hexdigest()
        directory = Path(workspace) / '.git/uif-original-effects'
        with _handoff_directory(directory) as fd:
            intent = decode(_retained_handoff_bytes(fd, original_id + '.json', 8192), limit=8192)
            fact = decode(_retained_handoff_bytes(fd, original_id + '.investigation-result', 8192), limit=8192)
        require(intent['operation']['fence'] == asdict(fence)
                and intent['operation']['original_id'] == original_id and intent['attempt_id'] == attempt_id
                and fact['operation'] == intent['operation'] and fact['attempt_id'] == attempt_id
                and intent['route'] == asdict(self.remote.routes['OffMenu']),
                'authority_successor_report_recovery_binding')
        operation = Operation(fence, original_id, intent['operation']['payload_sha256'])
        response = self.remote.provider_result(operation)
        pinned_sha(response.receipt_sha256)
        raw = response.read(256 * 1024 + 1)
        result = decode(raw, limit=256 * 1024)
        choices = result.get('choices')
        require(type(choices) is list and len(choices) == 1 and type(choices[0]) is dict
                and type(choices[0].get('message')) is dict and not choices[0]['message'].get('tool_calls'),
                'authority_successor_provider_result')
        content = choices[0]['message'].get('content')
        require(type(content) is str and fact == {'operation': asdict(operation), 'attempt_id': attempt_id,
                'provider_receipt_sha256': response.receipt_sha256, 'result_sha256': sha256(raw).hexdigest(),
                'content_sha256': sha256(content.encode()).hexdigest()},
                'authority_successor_report_recovery_result')
        body = render_investigation_report(content.encode(), issue=issue, run=run,
                scope_sha256=scope_sha256, attempt_id=attempt_id)
        report_operation = self._linear_operation(fence, attempt_id, '_publish_run_report', 'comment', {'body': body})
        with _handoff_directory(directory) as fd:
            saved = _retained_handoff_bytes(fd, report_operation.original_id + '.linear', 8192)
        require(saved == wire(asdict(report_operation)), 'authority_successor_report_recovery_original')
        require(type(include_original) is bool, 'authority_successor_report_read_shape')
        if include_original:
            return content.encode(), body, operation, response.receipt_sha256
        return content.encode(), body

    def observe_successor_report(self, fence, attempt_id, issue, run, scope_sha256, workspace):
        _, body = self._successor_report_original(fence, attempt_id, issue, run, scope_sha256, workspace)
        return self.observe_stage_report(fence, attempt_id, body)

    def selected(self, project, issue, scope_sha):
        return self.assignment(project, issue.id, scope_sha) is not None

    def verify_workspace(self, owner, issue, grant, *, review_postimage=None):
        # Native preparation must not switch an unrelated/dirty worktree or
        # recreate a missing candidate from a connector's hash assertion.
        root = owner.cfg.workspace.resolved_root().resolve(strict=True)
        # Only a per-original private clone is writable. A shared checkout or a
        # linked worktree could mutate another owner's Git index or refs.
        claim_id = grant.claim(self.remote.identity).request_id
        installation = self.installation()
        item = installation['assignments'][issue.id]
        project = getattr(owner, 'project_name', 'OffMenu')
        require(project == item.get('project', 'OffMenu')
                and root == Path(installation['workspace_root'] if project == 'OffMenu'
                                 else item['workspace_root']), 'authority_isolated_claim_workspace')
        path = root / issue.identifier
        require(path.parent == root and path.resolve(strict=True) == path, 'authority_workspace_identity')
        info = path.stat()
        require(item['workspace_binding'] == {'original_claim_id': claim_id, 'path': str(path),
                        'device': info.st_dev, 'inode': info.st_ino} and not info.st_mode & 0o077,
                'authority_isolated_claim_workspace')
        return _verify_source_checkout(path, grant.source, item['git_config_sha256'], review_postimage)

    def _review_postimage(self, owner, issue, grant, record):
        if not record.get('candidate_tree'):
            return None
        path = owner.cfg.workspace.resolved_root() / issue.identifier / '.stokowski/review-binding.json'
        if not path.is_file():
            return None  # original normal entry precedes the native checkpoint
        require(path.resolve(strict=True) == path, 'authority_review_checkpoint_path')
        binding = decode(path.read_bytes(), limit=64_000)
        require(binding['issue_id'] == issue.id and binding['kind'] == 'git'
                and binding['scope_sha256'] == grant.scope_sha256
                and binding['state'] == 'independent-review'
                and binding['run'] == owner._issue_state_runs.get(issue.id, 1),
                'authority_original_review_binding')
        return (binding['candidate'], record['candidate_tree'], binding['branch'])

    def _restore_review_announcement(self, owner, issue, grant, current, record, path):
        item = self.installation()['assignments'][issue.id]
        mark = item.get('fresh_assessment')
        author = item.get('review_of', {}).get(record['attempt'])
        if (mark is None or author != mark['attempt_id'].removesuffix('-assess') + '-investigate'
                or record['attempt'] != author + '-auto-review'):
            return
        run = owner._issue_state_runs.get(issue.id, 1)
        original_id = self._linear_original_id(current.lease.fence, author, '_announce_review_state', 'comment')
        with _handoff_directory(path / '.git/uif-original-effects') as fd:
            try:
                raw = _retained_handoff_bytes(fd, original_id + '.review-continuation', 64_000)
            except FileNotFoundError:
                return  # Existing historical tracking retains its own original; never infer it posted.
        saved = decode(raw, limit=64_000)
        body = saved.get('tracking_body')
        operation = self._linear_operation(current.lease.fence, author, '_announce_review_state', 'comment', {'body':body})
        require(saved.get('schema') == 'uif.marked-review-continuation/1'
                and saved.get('fence') == asdict(current.lease.fence) and saved.get('attempt_id') == author
                and saved.get('tracking_operation') == asdict(operation)
                and saved.get('settlement', {}).get('run') == run
                and saved['settlement'].get('scope_sha256') == grant.scope_sha256
                and saved['settlement'].get('issue_id') == issue.id
                and saved['settlement'].get('event') == 'complete'
                and saved['settlement'].get('target') == 'independent-review'
                and owner._issue_current_state.get(issue.id) == 'independent-review'
                and current.attempt_id in (author, record['attempt'])
                and current.lease.fence.source == grant.source and current.lease.fence.scope == grant.scope,
                'authority_review_announcement_original')
        self._native_state_marker(body, state='independent-review', run=run,
                workflow=owner._workflow_name_for(issue))
        proof = self.remote.transport.request('/v1/review/read', {'current':asdict(current.lease),
                'review_attempt_id':record['attempt'], 'author_attempt_id':author})
        require(proof.get('checkpoint_kind') == 'source-free-binding/1'
                and proof.get('fence') == asdict(current.lease.fence)
                and proof.get('candidate', {}).get('review_attempt_id') == record['attempt']
                and proof['candidate'].get('author_attempt_id') == author
                and proof['candidate'].get('issue_id') == issue.id
                and proof['candidate'].get('scope_sha256') == grant.scope_sha256
                and proof['candidate'].get('source') == asdict(grant.source)
                and proof['candidate'].get('candidate_tree') is None,
                'authority_review_announcement_bound')
        receipt = self.remote.transport.request('/v1/linear/receipt', {'operation':asdict(operation)}, allow_absent=True)
        require(receipt is not None, 'authority_review_announcement_unknown')
        self._verified_terminal(operation, receipt)
        require(self.assignment(owner.project_name, issue.id, grant.scope_sha256) == grant
                and owner._issue_state_runs.get(issue.id, 1) == run
                and owner._issue_current_state.get(issue.id) == 'independent-review'
                and issue.id not in owner.running and issue.id not in owner.completed
                and owner.pool is not None and not owner.pool.is_paused(owner.project_name),
                'authority_review_announcement_owner')
        owner._announced_states.add((issue.id, 'independent-review', run))

    @staticmethod
    def _native_state_marker(body, *, state, run, workflow):
        require(type(body) is str, 'authority_native_state_marker')
        prefix, separator, human = body.partition('\n\n')
        match = re.fullmatch(r'<!-- stokowski:state (.{1,4096}) -->', prefix)
        require(match is not None and separator, 'authority_native_state_marker')
        marker = decode(match[1].encode(), limit=8192)
        expected = {'state':state, 'run':run, 'timestamp':marker.get('timestamp')}
        text = f'**[Stokowski]** Entering state: **{state}** (run {run})'
        if workflow:
            expected['workflow'] = workflow
            text += f' · workflow `{workflow}`'
        require(type(run) is int and run > 0 and type(marker.get('run')) is int
                and marker == expected and human == text, 'authority_native_state_marker')
        return prefix, human, marker

    def _first_workspace(self, path, grant, existing):
        # New native execution may never borrow dirty files, ignored files,
        # another claim's private settlement, index or recovered evidence.
        # Within the same process native-owned changes survive stage switches
        # only on the independently read current fence.
        issue_id = grant.scope.key.issue_id
        if existing is not None and self._seen_fences.get(issue_id) == existing.lease.fence:
            require(self._private_postimages.get(issue_id) == workspace_recovery_digest(path),
                    'authority_private_checkpoint_changed')
            return
        state = subprocess.check_output(['git', '--no-optional-locks', '-C', str(path), 'status',
                    '--porcelain=v1', '-z', '--ignored', '--untracked-files=all'], timeout=10,
                    stderr=subprocess.DEVNULL)
        if not state and not (path / '.stokowski').exists():
            _verify_fresh_tree(path, grant.source.head)
            # Includes raw checkout bytes, index and file modes. Git status
            # alone misses skip-worktree and assume-unchanged differences.
            require(self.installation()['assignments'][issue_id]['prepared_tree_sha256']
                    == workspace_recovery_digest(path), 'authority_private_initial_bytes_changed')
            return
        expected = self.installation()['assignments'][grant.scope.key.issue_id].get('recovered_tree_sha256')
        require(existing is not None and expected and expected == workspace_recovery_digest(path),
                'authority_dirty_workspace_needs_original_reconstruction')


    @contextmanager
    def bind_dispatch(self, owner, issue, scope_sha, record, *, stage=None):
        grant = self.assignment(owner.project_name, issue.id, scope_sha)
        require(grant is not None and record['attempt'] in grant.attempts, 'authority_attempt_not_selected')
        normal = self.normal_delivery_proof(issue.id)
        role = ('UIF' if stage == 'independent-review' else 'OffMenu') if normal is not None else self.attempt_account(grant, record['attempt'])
        expected_review = self.installation()['assignments'][issue.id].get('review_of', {}).get(record['attempt'])
        require(record.get('review_of') == expected_review
                and record.get('reviewer_project') == ('UIF' if role == 'UIF' else None),
                'authority_review_author_changed')
        expected = self._review_postimage(owner, issue, grant, record) if role == 'UIF' or normal is not None else None
        path = self.verify_workspace(owner, issue, grant, review_postimage=expected)
        prior = None if grant.previous is not None else self.remote.read_claim(owner.project_name, issue.id, False)
        if grant.previous is not None:
            # The successor starts on separately prepared bytes. If it is
            # already issued, recover its exact original for later stages.
            try:
                original = self.original_lease(grant)
            except Hold as error:
                if str(error) != 'authority_original_reclaim_unverified':
                    raise
            else:
                prior = self.remote.read_claim(owner.project_name, issue.id, False)
                require(prior is not None and prior.lease.fence == original.fence, 'authority_original_reclaim_changed')
        key = grant.claim(self.remote.identity).request_id
        evidence = path / '.git/uif-original-effects'
        require(not (evidence / (key + '.receiving')).exists() or (evidence / (key + '.received')).exists(),
                'authority_original_handoff_pending')
        require(not (evidence / (key + '.settled')).exists() or (evidence / (key + '.released')).exists(),
                'authority_original_release_pending')
        self._first_workspace(path, grant, prior)
        if role == 'UIF' and stage == 'independent-review' and prior is not None:
            self._restore_review_announcement(owner, issue, grant, prior, record, path)
        # Only the owner's protected installation can classify this original.
        # Unmarked existing attempts keep their existing dispatch path.
        item = self.installation()['assignments'][issue.id]
        fresh = item.get('fresh_assessment')
        if 'fresh_assessment' in item:
            require(type(fresh) is dict and fresh.keys() == {'attempt_id', 'first_intent_sha256'}
                    and fresh['attempt_id'] == grant.attempts[0],
                    'authority_dispatch_installation_scope')
            pinned_sha(fresh['first_intent_sha256'])
        if fresh is not None and (stage == 'investigate' or
                record['attempt'] == fresh['attempt_id'].removesuffix('-assess') + '-investigate'):
            raise Hold('authority_marked_successor_first_entry_required')
        marked = fresh is not None and fresh['attempt_id'] == record['attempt']
        admin = False
        if marked:
            require(stage == 'assess' and owner.project_name == 'OffMenu' and 'project_intake' in record
                    and grant.first_intent_sha256 == fresh['first_intent_sha256']
                    and (prior is None or prior.attempt_id == record['attempt']),
                    'authority_dispatch_fresh_assessment_scope')
            require(self._verified_assessment_report_sink is not None, 'authority_assessment_native_report_sink')
            from .fresh_assessment_dispatch import observe_fresh_assessment_dispatch, retain_fresh_assessment_dispatch
            selected_run = owner._issue_state_runs.get(issue.id, 1)

            def verify_installed(current_owner, current_issue, run, current_grant):
                require(current_owner is owner and current_issue is issue and current_grant == grant
                        and self.assignment(owner.project_name, issue.id, scope_sha) == grant
                        and owner._issue_state_runs.get(issue.id, 1) == run == selected_run
                        and self.installation()['assignments'][issue.id].get('fresh_assessment') == fresh,
                        'authority_dispatch_installation_changed')

            def verify_owner():
                verify_installed(owner, issue, selected_run, grant)
                task = owner._tasks.get(issue.id)
                require(issue.id not in owner.running and issue.id not in owner.claimed
                        and (task is None or task.done()) and issue.id not in owner._pending_gates
                        and issue.id not in owner.completed and issue.id not in getattr(owner, '_terminal_observed', {})
                        and issue.id not in owner.retry_attempts
                        and owner._issue_current_state.get(issue.id, 'assess') == 'assess'
                        and owner.pool is not None and not owner.pool.is_paused(owner.project_name),
                        'authority_marked_initial_owner_busy')

            def verify_initial(current_owner, current_issue, run, current_grant):
                verify_installed(current_owner, current_issue, run, current_grant)
                if prior is None:
                    verify_owner()
            prior = retain_fresh_assessment_dispatch(self, owner, issue, selected_run,
                        scope_sha, verify_first_dispatch_applicability=verify_initial, allow_create=prior is None)
            claim = observe_fresh_assessment_dispatch(
                self, owner, issue, selected_run, scope_sha, prior.lease,
                verify_first_dispatch_applicability=verify_installed,
                expected_intent_sha256=fresh['first_intent_sha256'])
        else:
            if normal is not None:
                require(stage in {'independent-review', 'publish'}
                        and dict(normal.stage_attempts).get(stage) == record['attempt']
                        and not record.get('write_roots'), 'normal_delivery_stage_not_selected')
                from ..stokowski_normal_delivery_native import advance
                claim = advance(self, normal, record['attempt'])
            elif owner.project_name == 'OffMenu':
                claim = self.remote.acquire(grant, record['attempt'])
            else:
                admin = stage == 'assess' and record == self.assess_only_admission(
                    owner.project_name, issue.id, scope_sha)
                require((admin or stage not in {'assess', 'independent-review', 'publish'})
                        and not record.get('write_roots') and not record.get('project_intake'),
                        'authority_native_codex_only_project')
                if admin:
                    require(prior is None, 'authority_assess_only_original_already_claimed')
                    cfg = owner._states_for(issue).get('assess')
                    require(cfg is not None and cfg.type == 'agent' and cfg.admission_review
                            and cfg.permission_mode == 'plan' and cfg.session == 'fresh'
                            and not cfg.publication and not getattr(cfg.hooks, 'on_stage_enter', None),
                            'authority_assess_only_native_stage')
                claim = self.remote.acquire(grant, record['attempt'], project=owner.project_name)
        @contextmanager
        def bound_claim():
            self._seen_fences[issue.id] = claim.lease.fence
            self._private_postimages[issue.id] = workspace_recovery_digest(path)
            binding = self._running.set((grant, claim))
            checkpoint_context = self._review_checkpoint_context.set((owner, issue, record))
            marker = self._admin_assessment.set(issue.id if admin else None)
            try:
                yield
            finally:
                self._admin_assessment.reset(marker)
                self._review_checkpoint_context.reset(checkpoint_context)
                self._running.reset(binding)

        if not marked:
            with bound_claim():
                yield
            return

        # This is a local transport-attempt fence, not an approval or a permit.
        # Commit before requesting entry: even if an interrupted call did not
        # reach the server, later polls/processes may only observe this original.
        name = key + '.assessment-dispatch-enter'
        raw = wire({'schema': 'uif.fresh-assessment-dispatch-attempt/1',
                    'fence': asdict(claim.lease.fence), **fresh})
        require(len(raw) <= 8192, 'authority_dispatch_transport_intent_size')
        with _handoff_directory(evidence) as fd:
            try:
                _retained_handoff_bytes(fd, name, 8192)
            except FileNotFoundError:
                verify_owner()
                try:
                    _publish_private_original(fd, name, raw, prefix='.assessment-dispatch-', before_publish=verify_owner)
                except FileExistsError:
                    created = False
                else:
                    created = True
            else:
                created = False
            require(_retained_handoff_bytes(fd, name, 8192) == raw,
                    'authority_dispatch_transport_original_changed')
        if not created:
            self.remote.transport.observe_fresh_assessment_permission(claim, fresh)
            raise Hold('authority_dispatch_transport_original_already_attempted')
        verify_owner()
        with self.remote.transport.fresh_assessment_permission(claim, fresh) as permit, bound_claim():
            scope = self._fresh_assessment.set(_FreshAssessmentExecution(claim, path, permit))
            try:
                yield
            finally:
                self._fresh_assessment.reset(scope)

    def attach_fresh_assessment_winner(self, owner, issue, previous):
        execution = self._fresh_assessment.get()
        if execution is None:
            return
        attempt = owner.running.get(issue.id)
        task = owner._tasks.get(issue.id)
        require(attempt is not None and attempt is not previous and attempt.state_name == 'assess'
                and execution.claim.lease.fence.scope.key.issue_id == issue.id
                and isinstance(task, asyncio.Task), 'authority_dispatch_winner')
        execution.permit.attach(task)

    @contextmanager
    def fresh_assessment_worker(self, owner, issue, attempt):
        execution = self._fresh_assessment.get()
        if execution is None:
            yield
            return
        task = asyncio.current_task()
        require(task is execution.permit.winner and owner._tasks.get(issue.id) is task
                and owner.running.get(issue.id) is attempt, 'authority_dispatch_winner')
        try:
            yield
        finally:
            execution.permit.revoke()

    @contextmanager
    def settlement_context(self, owner, issue, attempt):
        require(self._recipient_execution.get() is None, 'authority_recovery_later_stage_held')
        record = getattr(attempt, 'settlement_record', None)
        require(owner.running.get(issue.id) is attempt and isinstance(record, dict)
                and record.get('issue_id') == issue.id and record.get('state') == attempt.state_name
                and record.get('session_id') == attempt.session_id and record.get('run') ==
                owner._issue_state_runs.get(issue.id, 1), 'authority_original_settlement_identity')
        pair = self._running.get()
        authority_attempt = self.authority_attempt_id(owner, issue, attempt)
        if pair is None:
            grant = self.assignment(owner.project_name, issue.id, record.get('scope_sha256'))
            require(grant is not None and authority_attempt in grant.attempts, 'authority_recovery_grant')
            try:
                claim = self.remote.read_claim(owner.project_name, authority_attempt, True)
            except HistoricalClaimRequired:
                raise _HistoricalSettlementRequired('authority_historical_original_required') from None
            require(claim is not None and claim.lease.fence.scope == grant.scope
                    and claim.lease.fence.source == grant.source
                    and claim.lease.fence.coordinator_epoch == grant.expected_coordinator_epoch,
                    'authority_recovery_fence')
            require(self.original_lease(grant).fence == claim.lease.fence,
                    'authority_original_claim_not_current')
            expected = None
            normal = self.normal_delivery_proof(issue.id)
            if normal is not None:
                admitted = self.ordinary_admissions(owner.project_name, issue.id, grant.scope_sha256)
                require(admitted.get(attempt.state_name, {}).get('attempt') == authority_attempt,
                        'normal_delivery_stage_not_selected')
                expected = self._review_postimage(owner, issue, grant, admitted[attempt.state_name])
            elif attempt.state_name == 'independent-review':
                author = self.installation()['assignments'][issue.id].get('review_of', {}).get(attempt.session_id)
                require(author in grant.attempts, 'authority_recovery_review_author')
                proof = self.remote.transport.request('/v1/review/read', {'current': asdict(claim.lease),
                    'review_attempt_id': attempt.session_id, 'author_attempt_id': author})
                candidate = proof['candidate']
                require(proof['fence'] == asdict(claim.lease.fence)
                        and digest(candidate) == proof['candidate_sha256']
                        and candidate['source'] == asdict(grant.source) and candidate['issue_id'] == issue.id
                        and candidate['scope_sha256'] == grant.scope_sha256,
                        'authority_recovery_review_candidate')
                expected = self._review_postimage(owner, issue, grant, candidate)
            path = self.verify_workspace(owner, issue, grant, review_postimage=expected)
            self._first_workspace(path, grant, claim)
            pair = (grant, claim)
        require(pair[0].scope.key.issue_id == issue.id and pair[1].attempt_id == authority_attempt,
                'authority_late_settlement')
        value = self._running.set(pair)
        try:
            yield pair
        finally:
            self._running.reset(value)

    def source_spec(self, issue_id, author):
        return self.installation()['assignments'].get(issue_id, {}).get('source_overlays', {}).get(author)

    def supports_source(self, issue_id, record):
        spec = self.source_spec(issue_id, record['attempt'])
        if spec is None:
            return False
        members = pinned_members(spec, record['write_roots'])
        return all(pin['writable'] or path in record['read_paths']
                   or any(path.startswith(root + '/') for root in record.get('read_roots', ()))
                   for path, pin in members.items())

    def source_receiver(self, issue_id, author):
        spec = self.source_spec(issue_id, author['attempt'])
        require(spec and self.supports_source(issue_id, author), 'authority_source_receiver_unavailable')
        return SourceTools(self.remote, self.current, issue_id, author['attempt'],
                           pinned_members(spec, author['write_roots']),
                           spec['public_source_receipt_sha256'])

    def checkpoint_source(self, issue_id, author):
        """Freeze the exact DO-owned result. The clean Foo clone stays at source."""
        receiver = self.source_receiver(issue_id, author)
        claim = self.current(issue_id)
        registered = receiver.list(claim)
        revision = registered['revision']
        require(revision > 0, 'authority_source_no_candidate')
        reply = self.remote.transport.request('/v1/source/checkpoint', {
            'current': asdict(claim.lease), 'attempt_id': author['attempt'], 'revision': revision})
        artifact = reply['candidate']
        require(artifact['schema'] == 'uif.source-candidate/1' and artifact['revision'] == revision
                and artifact['fence'] == asdict(claim.lease.fence) and artifact['source'] == asdict(claim.lease.fence.source)
                and artifact['public_source_receipt_sha256'] == receiver.source_receipt
                and artifact['author_attempt_id'] == author['attempt'] and reply['candidate_sha256'] == digest(artifact),
                'authority_source_checkpoint_changed')
        return reply, review_diff(artifact, receiver.members)

    def retain_source_checkpoint(self, issue_id, author):
        def finish(request_id, content):
            receiver = self.source_receiver(issue_id, author)
            if receiver.list()['revision'] == 0:
                return
            checkpoint, _ = self.checkpoint_source(issue_id, author)
            spec = self.installation()['assignments'][issue_id]
            path = Path(spec['workspace_binding']['path']) / '.git/uif-original-effects'
            receipt = {'schema': 'uif.native-source-checkpoint/1', 'issue_id': issue_id,
                       'author_attempt_id': author['attempt'], 'request_id': request_id,
                       'report_sha256': sha256(content.encode()).hexdigest(),
                       'revision': checkpoint['candidate']['revision'],
                       'candidate_sha256': checkpoint['candidate_sha256']}
            _preserve(path, digest({'author': author['attempt']}) + '.checkpoint', wire(receipt))
        return finish

    def prepare_source_review(self, issue_id, author, record):
        require(self._recipient_execution.get() is None, 'authority_recovery_later_stage_held')
        if not self.source_spec(issue_id, author['attempt']):
            return record
        checkpoint, diff = self.checkpoint_source(issue_id, author)
        value = checkpoint['candidate_sha256']
        prompt = (record['prompt'] + '\nAuthority-owned candidate SHA-256: ' + value +
                  '\nExact UTF-8 diff against the pinned source follows. The unchanged Foo checkout '
                  'is the base. This candidate awaits the sole OffMenu publisher and its required '
                  'checks. Record the candidate SHA-256 in routing.source_candidate_sha256.\n' + diff)
        require(len(prompt.encode()) <= 64_000, 'authority_source_review_prompt_size')
        return dict(record, source_candidate_sha256=value, prompt=prompt)

    def retain_assessment_result(self, issue, record, run):
        """Private proof helper only; an exact first-dispatch binding must precede any mount."""
        from .assessment_readiness import project_assessment_readiness
        from .intake import intake_stages
        from ..quota_handoff import token

        attempt = intake_stages({}, 'OffMenu', issue, record['scope_sha256'], run)['assess']['attempt']
        require(record['attempt'] == attempt, 'authority_assessment_original_attempt')

        def finish(request_id, content):
            token(request_id)
            recipient = self._recipient_execution.get()
            execution = self._fresh_assessment.get() if recipient is None else recipient
            if recipient is not None:
                recipient.require_actor('turn', delegate_only=True)
            pair = self._running.get()
            require(pair is not None, 'authority_assessment_context')
            grant, original = pair
            fence = original.lease.fence

            def still_current():
                if recipient is None:
                    require(grant == self.assignment('OffMenu', issue.id, record['scope_sha256']),
                            'authority_assessment_claim_changed')
                    current = self.remote.read_claim('OffMenu', attempt, True)
                else:
                    recipient.require_actor('turn', delegate_only=True)
                    current = self.current(issue.id)
                require(grant.previous is None and grant.attempts[0] == attempt
                        and original.attempt_id == attempt and grant.scope.key.issue_id == issue.id
                        and grant.scope == fence.scope and grant.source == fence.source
                        and grant.expected_coordinator_epoch == fence.coordinator_epoch
                        and current is not None and current.attempt_id == attempt
                        and current.lease.fence == fence
                        and self.remote.clock().timestamp() < current.lease.expires_at,
                        'authority_assessment_claim_changed')

            def frozen_workspace():
                installation = self.installation()
                item = installation['assignments'][issue.id]
                binding = item['workspace_binding']
                root = Path(installation['workspace_root'])
                path = Path(binding['path'])
                require(path == root / issue.identifier, 'authority_assessment_workspace_binding')
                info = path.lstat()
                require(path.resolve(strict=True) == path and stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
                        and not info.st_mode & 0o077 and binding['device'] == info.st_dev
                        and binding['inode'] == info.st_ino
                        and (recipient is not None or
                             binding['original_claim_id'] == grant.claim(self.remote.identity).request_id),
                        'authority_assessment_workspace_binding')
                cfg = item['git_config_sha256']
                git_env = _clean_git_environment()
                _verify_source_checkout(path, grant.source, cfg, git_env=git_env)
                return path, wire(binding), cfg, workspace_recovery_digest(path)

            still_current()
            workspace = frozen_workspace()
            if execution is not None:
                require(execution.claim == original and execution.workspace == workspace[0]
                        and execution.report is None
                        and request_id == sha256(f'{attempt}:1'.encode()).hexdigest(),
                        'authority_assessment_one_fresh_provider_original')
            directory = workspace[0] / '.git/uif-original-effects'
            with _handoff_directory(directory) as fd:
                intent_raw = _retained_handoff_bytes(fd, request_id + '.json', 8192)
                identity = _clock_file_identity(os.fstat(fd))[:6]
            intent = decode(intent_raw, limit=8192)
            op = intent.get('operation')
            require(type(op) is dict and set(op) == {'fence', 'original_id', 'payload_sha256'}
                    and op['fence'] == asdict(fence) and op['original_id'] == request_id
                    and intent.get('attempt_id') == attempt
                    and intent.get('route') == asdict(self.remote.routes['OffMenu']),
                    'authority_assessment_provider_intent')
            response = self.remote.provider_result(Operation(fence, request_id, op['payload_sha256']))
            raw = response.read(256 * 1024 + 1)
            reply = decode(raw, limit=256 * 1024)
            choices = reply.get('choices')
            message = (choices[0].get('message') if type(choices) is list and choices
                       and type(choices[0]) is dict else reply if not choices else None)
            require(type(message) is dict and not message.get('tool_calls')
                    and message.get('content', message.get('response')) == content
                    and type(content) is str, 'authority_assessment_provider_content')
            projection = project_assessment_readiness(content.encode(), issue=issue.identifier, run=run)
            if execution is not None:
                from .fresh_assessment_render import render_fresh_assessment
                require(type(choices) is list and len(choices) == 1 and message.get('content') == content,
                        'authority_assessment_fresh_provider_shape')
                rendered = render_fresh_assessment(content.encode(), issue=issue, run=run,
                    scope_sha256=record['scope_sha256'], attempt_id=attempt)
            pinned_sha(response.receipt_sha256)
            fact = {'schema': 'uif.native-assessment-result/1', 'issue_id': issue.id,
                    'run': run, 'scope_sha256': record['scope_sha256'], 'attempt_id': attempt,
                    'operation': op, 'receipt_sha256': response.receipt_sha256,
                    'provider_body_sha256': sha256(raw).hexdigest(),
                    'report_sha256': projection.report_sha256}
            still_current()
            require(frozen_workspace() == workspace, 'authority_assessment_workspace_changed')
            name = digest({'assess': attempt}) + '.assessment'
            body = wire(fact)
            pin = sha256(body).hexdigest()
            with _handoff_directory(directory) as fd:
                require(_clock_file_identity(os.fstat(fd))[:6] == identity
                        and _retained_handoff_bytes(fd, request_id + '.json', 8192) == intent_raw,
                        'authority_assessment_provider_intent_changed')
                try:
                    _publish_private_original(fd, name, body, prefix='.owner-handoff-')
                except FileExistsError:
                    pass
                require(_retained_handoff_sha(fd, name, 8192) == pin,
                        'authority_original_handoff_bytes_changed')
                os.fsync(fd)
            if execution is not None:
                execution.report = _VerifiedAssessmentReport(run, content.encode(), rendered)
            return _RetainedHandoffOriginal(directory / name, pin)
        return finish

    def recipient_assessment_finisher(self, issue, record, run):
        require(self.recipient_task_active(issue.id, record['attempt'])
                and self._verified_assessment_report_sink is not None,
                'authority_recovery_assessment_finisher')
        return self.retain_assessment_result(issue, record, run)

    def fresh_assessment_finisher(self, issue, record, run):
        execution = self._fresh_assessment.get()
        if execution is None:
            return None
        require(execution.claim.attempt_id == record['attempt']
                and execution.claim.lease.fence.scope.key.issue_id == issue.id,
                'authority_assessment_finisher_context')
        return self.retain_assessment_result(issue, record, run)

    def verified_fresh_assessment_report(self, issue, attempt, workspace, state):
        execution = self._fresh_assessment.get()
        return self._verified_assessment_report(execution, issue, attempt, workspace, state)

    def _verified_assessment_report(self, execution, issue, attempt, workspace, state):
        recipient = self._recipient_execution.get()
        if recipient is not None:
            require(execution is recipient, 'authority_recovery_assessment_report')
            recipient.require_actor(owner_only=True)
        require(execution is not None and state == 'assess' and attempt.state_name == 'assess'
                and execution.claim.lease.fence.scope.key.issue_id == issue.id
                and Path(workspace) == execution.workspace,
                'authority_assessment_report_context')
        pair = self._running.get()
        report = execution.report
        require(pair is not None and pair[1] == execution.claim
                and attempt.session_id == execution.claim.attempt_id and report is not None,
                'authority_assessment_report_original')

        def read_original(issue_id, session_id, run):
            if recipient is not None:
                recipient.require_actor(owner_only=True)
            active = self._recipient_execution.get() if recipient is not None else self._fresh_assessment.get()
            require(active is execution and self._running.get() == pair
                    and execution.report is report and (issue_id, session_id, run) ==
                    (issue.id, execution.claim.attempt_id, report.run),
                    'authority_assessment_report_binding')
            return _native_report(report.raw.decode()), parse_assessment_report(report.raw), report.body
        return read_original

    def retain_final_review(self, request_id, content):
        require(self._recipient_execution.get() is None, 'authority_recovery_later_stage_held')
        grant, original = self._running.get()
        config = self.installation()['assignments'][grant.scope.key.issue_id]
        author = config.get('review_of', {}).get(original.attempt_id)
        require(author in grant.attempts, 'authority_final_review_owner')
        directory = Path(config['workspace_binding']['path']) / '.git/uif-original-effects'
        intent_file = directory / (request_id + '.json')
        require(intent_file == intent_file.resolve(strict=True), 'authority_final_request_original')
        intent = decode(intent_file.read_bytes(), limit=8192)
        op = intent['operation']
        require(op['fence'] == asdict(original.lease.fence) and op['original_id'] == request_id
                and intent['attempt_id'] == original.attempt_id and
                intent['route'] == asdict(self.remote.routes['UIF']), 'authority_final_reviewer_route')
        operation = Operation(original.lease.fence, request_id, op['payload_sha256'])
        response = self.remote.provider_result(operation)
        raw = response.read()
        message = decode(raw, limit=256*1024)['choices'][0]['message']
        require(not message.get('tool_calls') and message.get('content') == content,
                'authority_final_review_content')
        fenced = re.search(r'```json\s*(.*?)\s*```', content, re.IGNORECASE | re.DOTALL)
        report = decode((fenced.group(1) if fenced else content).encode(), limit=64_000)
        fact = {'schema': 'uif.native-review-result/1', 'attempt_id': original.attempt_id,
                'author_attempt_id': author, 'operation': op, 'receipt_sha256': response.receipt_sha256,
                'body_sha256': sha256(raw).hexdigest(), 'report_sha256': digest(report)}
        return _preserve(directory, digest({'review': original.attempt_id}) + '.reviewed', wire(fact))

    def source_publisher_artifact(self, issue, record, path):
        """Bind a separately reviewed overlay to the existing sole publisher."""
        require(self._recipient_execution.get() is None, 'authority_recovery_later_stage_held')
        grant, claim = self._running.get()
        spec = self.installation()['assignments'][issue.id]
        require(spec.get('publisher') == 'offmenu-cloud' and spec.get('publisher_target') ==
                {'repository': grant.source.repository, 'base': grant.source.branch}
                and str(path) == spec['workspace_binding']['path'], 'authority_source_publisher_custody')
        author = spec.get('review_of', {}).get(claim.attempt_id)
        source = self.source_spec(issue.id, author)
        require(source is not None, 'authority_source_author_receipt')
        proof = self.remote.transport.request('/v1/review/read', {
            'current': asdict(self.current(issue.id).lease), 'review_attempt_id': claim.attempt_id,
            'author_attempt_id': author})
        require(proof['fence'] == asdict(claim.lease.fence) and digest(proof['candidate']) == proof['candidate_sha256'],
                'authority_source_reviewer_receipt')
        expected = proof['candidate']['source_candidate_sha256']
        review = record['accepted_review']
        routing = review['routing']
        require(expected == routing.get('source_candidate_sha256') and record['binding']['issue_id'] == issue.id
                and record['binding']['scope_sha256'] == grant.scope_sha256
                and review.get('verdict') == 'approve', 'authority_source_accepted_review')
        # The reviewer cannot change an already frozen source revision. Read it
        # directly under the original author and same lease for the publisher.
        members = source['members']
        tool = SourceTools(self.remote, self.current, issue.id, author, members,
                           source['public_source_receipt_sha256'])
        current = self.current(issue.id)
        listed = tool.list(current)
        require(listed['sealed'], 'authority_source_checkpoint_not_sealed')
        reply = self.remote.transport.request('/v1/source/checkpoint', {
            'current': asdict(current.lease), 'attempt_id': author, 'revision': listed['revision']})
        artifact = reply['candidate']
        require(expected == reply['candidate_sha256'] == digest(artifact) and
                artifact['fence'] == asdict(claim.lease.fence) and artifact['source'] == asdict(grant.source)
                and artifact['author_attempt_id'] == author, 'authority_source_publisher_candidate_changed')
        review_diff(artifact, members)
        review_path = path / '.git/uif-original-effects' / (digest({'review': claim.attempt_id}) + '.reviewed')
        require(review_path == review_path.resolve(strict=True), 'authority_review_output_path')
        output = decode(review_path.read_bytes(), limit=8192)
        require(output['attempt_id'] == claim.attempt_id and output['author_attempt_id'] == author
                and output['report_sha256'] == digest(review) and output['operation']['fence'] == asdict(claim.lease.fence),
                'authority_review_output_binding')
        op = Operation(claim.lease.fence, output['operation']['original_id'], output['operation']['payload_sha256'])
        actual = self.remote.provider_result(op)
        require(actual.receipt_sha256 == output['receipt_sha256'] and
                sha256(actual.read()).hexdigest() == output['body_sha256'], 'authority_review_output_changed')
        directory = path / '.git/uif-owner-handoffs'
        receipt = {'schema': 'uif.source-overlay-publisher-handoff/1', 'publisher': 'offmenu-cloud',
                   'target': spec['publisher_target'], 'issue_id': issue.id, 'candidate': artifact,
                   'candidate_sha256': expected, 'accepted_review': review, 'binding': record['binding'],
                   'review_input_binding_sha256': proof['candidate_sha256'], 'review_output': output}
        return _retain_handoff_original(directory, expected + '.json', wire(receipt), HANDOFF_RECEIPT_LIMIT)

    def review_candidate(self, issue_id, record, final_prompt):
        require(self._recipient_execution.get() is None, 'authority_recovery_later_stage_held')
        grant, _ = self._running.get()
        claim = self.current(issue_id)
        author, reviewer = record['review_of'], record['attempt']
        candidate = {'kind':'uif.native-review-candidate/1', 'issue_id': issue_id,
                           'scope_sha256': record['scope_sha256'], 'source': asdict(grant.source),
                           'review_attempt_id': reviewer, 'author_attempt_id': author,
                           'candidate_tree': record.get('candidate_tree'),
                           'review_prompt_sha256': sha256(record['prompt'].encode()).hexdigest()}
        if record.get('source_candidate_sha256') is not None:
            candidate['source_candidate_sha256'] = record['source_candidate_sha256']
        expected = digest(candidate)
        reply = self.remote.transport.request('/v1/review/read',
                    {'current': asdict(claim.lease), 'review_attempt_id': reviewer, 'author_attempt_id': author})
        require(reply['candidate_sha256'] == expected and reply['fence'] == asdict(claim.lease.fence)
                and reply['send_prompt_sha256'] == sha256(final_prompt.encode()).hexdigest(),
                'authority_review_candidate_changed')

    def retain_intent(self, intent):
        permit = self._recipient_execution.get()
        if permit is not None:
            permit.require_actor('turn', delegate_only=True)
            if permit.stage in ('assess', 'marked-investigation'):
                require(intent.route == permit.route and intent.operation.original_id ==
                        sha256(f'{permit.claim.attempt_id}:1'.encode()).hexdigest(),
                        'authority_recovery_provider_original')
        pair = self._running.get()
        require(pair is not None and pair[1].lease.fence == intent.operation.fence and
                pair[1].attempt_id == intent.attempt_id, 'authority_provider_original_context')
        item = self.installation()['assignments'][pair[0].scope.key.issue_id]
        directory = Path(item['workspace_binding']['path']) / '.git/uif-original-effects'
        return _retain_handoff_original(directory, intent.operation.original_id + '.json',
                                        wire(asdict(intent)), 8192).path

    def select_openrouter_text(self, issue_id, record, *, retained_only=False):
        """Select the ordinary author route from installed evidence or its own journal."""
        grant = self.assignment('OffMenu', issue_id, record['scope_sha256'])
        if grant is None or grant.source.repository != 'maldous/offmenu':
            return None
        item = self.installation()['assignments'][issue_id]
        attempt_id = record['attempt']
        if (item.get('fresh_assessment') or item.get('write_roots')
                or attempt_id not in grant.attempts or attempt_id in item.get('review_of', {})):
            return None
        original_id = self._openrouter_text_id(issue_id, attempt_id)
        directory = Path(item['workspace_binding']['path']) / '.git/uif-original-effects'
        try:
            with _handoff_directory(directory) as fd:
                _retained_handoff_bytes(fd, original_id + '.json', 8192)
        except FileNotFoundError:
            pass
        else:
            # A lost mount cannot make an existing original safe to switch.
            require(self._openrouter_text is not None, 'authority_openrouter_original_route_unmounted')
            return self._openrouter_text[0].copy()
        if retained_only or self._openrouter_text is None:
            return None
        route, adapter = self._openrouter_text
        discovery = self._installed_provider_discovery()
        request = PoolRequest(grant.scope.key, grant.source.repository, digest(asdict(grant.source)),
            grant.scope_sha256, original_id, 'ordinary-software', 'author', 'new',
            (adapter.route.route_id,))
        selected = discovery.select(request, owner_paused=False, pending_original=False)
        return route.copy() if selected.route == adapter.route else None

    @staticmethod
    def _openrouter_text_id(issue_id, attempt_id):
        return digest({'kind': 'uif.native-openrouter-text/1', 'issue_id': issue_id,
                       'attempt_id': attempt_id})

    def openrouter_text_turn(self, issue_id, *, route, prompt):
        """Prepare one no-tool ordinary author turn under the current claim."""
        from .openrouter import prepare_openrouter_call

        require(self._recipient_execution.get() is None and type(prompt) is str
                and 0 < len(prompt.encode('utf-8')) <= 4096, 'authority_openrouter_text_scope')
        claim = self.current(issue_id)
        item = self.installation()['assignments'][issue_id]
        require(claim.lease.fence.source.repository == 'maldous/offmenu'
                and not item.get('fresh_assessment') and not item.get('write_roots')
                and claim.attempt_id not in item.get('review_of', {}),
                'authority_openrouter_text_scope')
        original_id = self._openrouter_text_id(issue_id, claim.attempt_id)
        directory = Path(item['workspace_binding']['path']) / '.git/uif-original-effects'
        try:
            with _handoff_directory(directory) as fd:
                retained = decode(_retained_handoff_bytes(fd, original_id + '.json', 8192), limit=8192)
        except FileNotFoundError:
            retained = None
        deadline = (min(int(self.remote.clock().timestamp()) + 45, claim.lease.expires_at)
                    if retained is None else retained['request_not_after'])
        operation, payload = prepare_openrouter_call(claim, route=route, original_id=original_id,
            deadline=deadline, max_output_tokens=512, messages=[{'role': 'user', 'content': prompt}], tools=[])
        if retained is not None:
            require(retained == {'operation': asdict(operation), 'attempt_id': claim.attempt_id,
                'route': route, 'request_not_after': deadline,
                'prepared_sha256': digest({'prepared': payload, 'continuation': None})},
                'authority_openrouter_text_original_changed')
            return self.remote.provider_result(operation)
        return self.send_openrouter(operation, payload)

    def openrouter_result_text(self, issue_id, *, route, prompt):
        reply = self.openrouter_text_turn(issue_id, route=route, prompt=prompt)
        pinned_sha(reply.receipt_sha256)
        raw = decode(reply.read(256 * 1024 + 1), limit=256 * 1024)
        require(type(raw) is dict, 'authority_openrouter_text_result_unbound')
        choices = raw.get('choices')
        choice = choices[0] if type(choices) is list and len(choices) == 1 else None
        message = choice.get('message') if type(choice) is dict else None
        require(raw.get('model') == route['model'] and type(message) is dict
                and choice.get('finish_reason') == 'stop' and message.get('role') == 'assistant'
                and not message.get('tool_calls') and type(message.get('content')) is str
                and bool(message['content']), 'authority_openrouter_text_result_unbound')
        return message['content']

    def send_openrouter(self, operation, prepared, continuation=None):
        """Submit a prepared ordinary OffMenu turn inside its current native context."""
        require(self._recipient_execution.get() is None and type(operation) is Operation
                and type(prepared) is dict, 'authority_openrouter_native_context')
        # Copy through canonical wire format before crossing the owner read.
        data = {'prepared': prepared, 'continuation': continuation}
        copied = decode(wire(data), limit=128_000)
        prepared, continuation = copied['prepared'], copied['continuation']
        fence = operation.fence
        issue_id = fence.scope.key.issue_id
        claim = self.current(issue_id)
        item = self.installation()['assignments'][issue_id]
        route = prepared.get('route')
        deadline = prepared.get('deadline')
        require(fence == claim.lease.fence and fence.source.repository == 'maldous/offmenu'
                and prepared.get('attempt') == claim.attempt_id
                and prepared.get('originalId') == operation.original_id
                and type(route) is dict and route.get('provider') == 'openrouter'
                and route.get('model') == 'baidu/ernie-5.5-flash-preview:free'
                and route.get('upstream') == 'baidu'
                and type(deadline) is int and self.remote.clock().timestamp() < deadline <= claim.lease.expires_at
                and not item.get('fresh_assessment') and claim.attempt_id not in item.get('review_of', {}),
                'authority_openrouter_original_context')
        pinned_sha(operation.original_id)
        directory = Path(item['workspace_binding']['path']) / '.git/uif-original-effects'
        original = {'operation': asdict(operation), 'attempt_id': claim.attempt_id, 'route': route,
                    'request_not_after': deadline, 'prepared_sha256': digest(copied)}
        retained = _retain_handoff_original(directory, operation.original_id + '.json', wire(original), 8192)
        if not retained.created:
            return self.remote.provider_result(operation)
        return self.remote.send_openrouter(operation, prepared, continuation)

    def publisher_handoff(self, path, issue, record):
        """Export exactly one already accepted candidate for its existing sole publisher."""
        require(self._recipient_execution.get() is None, 'authority_recovery_later_stage_held')
        claim = self.current(issue.id)
        binding = record['binding']
        grant, _ = self._running.get()
        install = self.installation()['assignments'][issue.id]
        publisher = install.get('publisher')
        require(publisher == 'offmenu-cloud' and install.get('publisher_target') ==
                {'repository': binding['repo'], 'base': binding['base']}
                and path == Path(install['workspace_binding']['path'])
                and binding['kind'] == 'git' and binding['issue_id'] == issue.id
                and binding['repo'] == grant.source.repository and binding['scope_sha256'] == grant.scope_sha256
                , 'authority_publisher_handoff_scope')
        def git(*args):
            return subprocess.check_output(['git', '--no-optional-locks', '-C', str(path), *args],
                stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).strip()
        head = binding['candidate']
        require(git('rev-parse', 'HEAD').decode() == head
                and git('branch','--show-current').decode() == binding['branch']
                and git('show','-s','--format=%P',head).decode() == grant.source.head,
                'authority_publisher_candidate_parent')
        parent = grant.source.head
        directory = path / '.git/uif-owner-handoffs'
        directory.mkdir(mode=0o700, exist_ok=True)
        # Git writes no ref here. An accepted single-parent commit bundle can
        # be verified/imported by the existing owner's controlled checkout.
        with NamedTemporaryFile(dir=directory) as tmp:
            git('bundle', 'create', tmp.name, 'refs/heads/' + binding['branch'], '^' + parent)
            require(Path(tmp.name).stat().st_size <= 8*1024*1024, 'authority_candidate_bundle_size')
            candidate = Path(tmp.name).read_bytes()
        bundle = _retain_handoff_original(directory, head + '.bundle', candidate, HANDOFF_BUNDLE_LIMIT)
        receipt = {'schema':'uif.native-owner-candidate/1','publisher': publisher,
                   'issue_id':issue.id, 'fence':asdict(claim.lease.fence), 'binding':binding,
                   'accepted_review_sha256':digest(record['accepted_review']), 'candidate':head,
                   'tree':git('rev-parse',head+'^{tree}').decode(), 'parent':parent,
                   'bundle':bundle.path.name, 'bundle_sha256':bundle.producer_sha256,
                   'existing_publication_intent':record.get('publication_intent'),
                   'existing_publication_receipt':record.get('publication_receipt')}
        return _retain_handoff_original(directory, head + '.json', wire(receipt), HANDOFF_RECEIPT_LIMIT)

    def observe_owner_candidate(self, path, issue, candidate, receipt):
        """Project exact ordinary-Git original evidence for protected owner intake.

        This performs existing native status/claim observations only. It does not
        renew, publish or authorize the recipient. The owner must independently
        resolve its current fence before using these bytes.
        """
        pair = self._running.get()
        require(pair is not None and pair[0].scope.key.issue_id == issue.id,
                'authority_native_context')
        grant, original = pair
        require(self.assignment('OffMenu', issue.id, grant.scope_sha256) == grant,
                'authority_native_grant_changed')
        item = self.installation()['assignments'][issue.id]
        directory = path / '.git/uif-owner-handoffs'
        require(path == Path(item['workspace_binding']['path'])
                and type(candidate) is str and re.fullmatch(r'[0-9a-f]{40}', candidate)
                and type(receipt) is _RetainedHandoffOriginal
                and receipt.path == directory / (candidate + '.json'),
                'authority_handoff_receipt_target')
        status = self.remote.status()
        current = self.remote.read_claim('OffMenu', original.attempt_id, True)
        require(not status['stopped'] and status['coordinator_epoch'] == original.lease.fence.coordinator_epoch
                and current is not None and current.attempt_id == original.attempt_id
                and current.lease.fence == original.lease.fence
                and self.remote.clock().timestamp() < current.lease.expires_at,
                'authority_original_lease_changed')
        with _handoff_directory(directory) as fd:
            raw = _retained_handoff_bytes(fd, receipt.path.name, HANDOFF_RECEIPT_LIMIT)
        current_sha = sha256(raw).hexdigest()
        require(current_sha == receipt.producer_sha256, 'authority_handoff_receipt_bytes_changed')
        value = decode(raw, limit=HANDOFF_RECEIPT_LIMIT)
        require(raw == wire(value) and value['schema'] == 'uif.native-owner-candidate/1'
                and value['issue_id'] == issue.id and value['candidate'] == candidate
                and value['fence'] == asdict(current.lease.fence)
                and item.get('publisher') == value['publisher'] == 'offmenu-cloud',
                'authority_native_candidate_original')
        return NativeOwnerCandidateEvidence(raw, current_sha, current.lease.fence)

    def requires_publisher(self, issue_id, selected):
        normal = self.normal_delivery_proof(issue_id)
        if normal is not None:
            require(selected.get('binding') == asdict(normal.candidate.binding)
                    and selected['binding']['kind'] == 'git'
                    and type(selected.get('accepted_review')) is dict,
                    'normal_delivery_publication_candidate_changed')
            return False  # The separately enrolled Native publisher owns this exact turn.
        if selected['binding']['kind'] == 'git':
            return True
        overlays = self.installation()['assignments'][issue_id].get('source_overlays', {})
        # Native sees a clean private checkout even when the actual source
        # effect was a DO-owned candidate. A missing routing tag must never
        # turn such an accepted unit into automatic source-free publication.
        if selected['accepted_review'].get('routing', {}).get('source_candidate_sha256'):
            return True
        if overlays:
            raise Hold('authority_original_external_candidate_receipt_required')
        return False

    async def send_handoff(self, path, issue, reviewed):
        require(self._recipient_execution.get() is None, 'authority_recovery_later_stage_held')
        review_sha = reviewed['accepted_review'].get('routing', {}).get('source_candidate_sha256')
        if review_sha:
            receipt = await asyncio.to_thread(self.source_publisher_artifact, issue, reviewed, path)
            candidate = review_sha
        else:
            receipt = await asyncio.to_thread(self.publisher_handoff, path, issue, reviewed)
            candidate = reviewed['binding']['candidate']
        directory = path / '.git/uif-owner-handoffs'
        handoff_sha = await asyncio.to_thread(_verify_producer_handoff, receipt, directory, candidate)
        slot = self._slot.set('owner-candidate-handoff')
        try:
            body = ('Existing OffMenu publisher handoff, reviewed candidate ' + candidate
                    + '. Private receipt at ' + str(receipt.path) + ', SHA-256 ' + handoff_sha
                    + '. Publication awaits the existing publisher under its original authority.')
            await asyncio.to_thread(self.linear, 'comment', issue.id, {'body': body})
        finally:
            self._slot.reset(slot)
        return handoff_sha

    def prepare_handoff(self, path, grant, claim, settlement, destination):
        require(self._recipient_execution.get() is None, 'authority_recovery_later_stage_held')
        directory = path / '.git/uif-original-effects'
        name = grant.claim(self.remote.identity).request_id + '.receiving'
        intent = {'issue_id': grant.scope.key.issue_id, 'fence': asdict(claim.lease.fence),
                  'attempt_id': claim.attempt_id, 'run': settlement['run'],
                  'scope_sha256': grant.scope_sha256, 'native_publication': destination,
                  'workspace_sha256': workspace_recovery_digest(path)}
        _preserve(directory, name, wire(intent))

    async def receive_publisher(self, owner, issue, grant, claim, path):
        directory = path / '.git/uif-original-effects'
        key = grant.claim(self.remote.identity).request_id
        pending = directory / (key + '.receiving')
        complete = directory / (key + '.received')
        if not pending.is_file() or complete.exists():
            return True
        require(pending == pending.resolve(strict=True), 'authority_pending_handoff_path')
        intent = decode(pending.read_bytes(), limit=8192)
        require(intent['fence'] == asdict(claim.lease.fence) and intent['attempt_id'] == claim.attempt_id
                and intent['scope_sha256'] == grant.scope_sha256 and intent['issue_id'] == issue.id,
                'authority_original_handoff_changed')
        authority = owner._delivery_authority(intent['native_publication'])
        require(authority and authority.get('role') == 'publish', 'authority_publisher_role_changed')
        reviewed = await owner._accepted_publication(path, issue, intent['run'], authority)
        if self.requires_publisher(issue.id, reviewed):
            handoff_sha = await self.send_handoff(path, issue, reviewed)
            outcome = self.installation()['assignments'][issue.id].get('publisher_outcomes', {}).get(handoff_sha)
            if outcome is None:
                return False
            # The locally installed publisher witness and separately
            # authenticated controller completion must bind the same original.
            # A delivered comment/file alone cannot release publication custody.
            require(outcome.keys() == {'schema', 'publisher', 'handoff_sha256', 'fence',
                    'publication_original_id', 'repository', 'base', 'publication_receipt_sha256'}
                    and outcome['schema'] == 'uif.offmenu-publisher-outcome/1'
                    and outcome['publisher'] == 'offmenu-cloud' and outcome['handoff_sha256'] == handoff_sha
                    and outcome['fence'] == asdict(claim.lease.fence)
                    and outcome['repository'] == grant.source.repository and outcome['base'] == grant.source.branch
                    and isinstance(outcome['publication_original_id'], str) and outcome['publication_original_id'],
                    'authority_publisher_outcome_binding')
            pinned_sha(outcome['publication_receipt_sha256'])
            ack = self.remote.transport.request('/v1/completion/read', {'current': asdict(claim.lease)}, allow_absent=True)
            if ack is None:
                return False
            require(ack == asdict(Completion(claim.lease.fence, True, digest(outcome))),
                    'authority_publisher_outcome_unverified')
        _retain_handoff_original(directory, complete.name, wire(intent), 8192)
        return True

    async def reconcile_originals(self, native_owner, logger):
        """Resume retained UIF originals before the owner's existing reconcile tick.

        The owner supplies its current running-issue view. This callback does not
        allocate work or replace the owner's scheduler or native phase writers.
        """
        try:
            await self.receive_pending(native_owner)
        except (OSError, Hold):
            logger.warning('Native shared handoff observation unavailable')
        try:
            await asyncio.to_thread(self.receive_late_completions, native_owner)
        except (OSError, Hold):
            logger.warning('Native shared completion observation unavailable')
        if getattr(self, '_source_free_terminal', None) is not None:
            try:
                await self._source_free_terminal.reconcile(native_owner)
            except (OSError, Hold):
                logger.warning('Verified source-free terminal recovery unavailable')
        if self._prepare_marked_reviews is not None:
            require(callable(self._prepare_marked_reviews), 'authority_review_preparer_callback')
            try:
                await self._prepare_marked_reviews(native_owner)
            except (OSError, Hold):
                logger.warning('Native marked review preparation unavailable')

    async def receive_pending(self, native_owner):
        if native_owner.project_name != 'OffMenu':
            return
        # Provisioned ordinary assignments have no destination handoff.
        for issue_id, item in dict.items(self.installation()['assignments']):
            if (item.get('project', 'OffMenu') != 'OffMenu' or issue_id in native_owner.running
                    or self._receiving_after.get(issue_id, 0) > time.monotonic()):
                continue
            try:
                grant = self.assignment('OffMenu', issue_id, item['scope_sha256'])
                if grant is None:
                    continue
                path = Path(item['workspace_binding']['path'])
                key = grant.claim(self.remote.identity).request_id
                directory = path / '.git/uif-original-effects'
                pending = directory / (key + '.receiving')
                received = pending.with_suffix('.received')
                if not pending.is_file():
                    continue
                if received.exists() and pending.with_suffix('.settled').exists():
                    continue  # Existing late-release reconciler owns this milestone.
                # This is a backoff for one already-journaled original. The
                # existing native reconciliation tick remains its sole scheduler.
                self._receiving_after[issue_id] = time.monotonic() + 30
                with _handoff_directory(directory) as fd:
                    raw = _retained_handoff_bytes(fd, pending.name, 8192)
                    try:
                        complete = _retained_handoff_bytes(fd, received.name, 8192)
                    except FileNotFoundError:
                        complete = None
                intent = decode(raw, limit=8192)
                require(raw == wire(intent) and intent['issue_id'] == issue_id
                        and intent['scope_sha256'] == grant.scope_sha256,
                        'authority_original_handoff_changed')
                current = self.remote.read_claim('OffMenu', intent['attempt_id'], True)
                require(current is not None and intent['fence'] == asdict(current.lease.fence)
                        and self.original_lease(grant).fence == current.lease.fence,
                        'authority_handoff_no_longer_current')
                if complete is not None:
                    # Both records use the existing canonical intent bytes.
                    # Publication already verified; do not re-present it to
                    # the publisher or fetch a replacement review on restart.
                    require(complete == raw and workspace_recovery_digest(path) == intent['workspace_sha256'],
                            'authority_received_handoff_changed')
                    await asyncio.to_thread(self.record_settled, grant, current, path)
                    continue
                issue = await native_owner._ensure_linear_client().fetch_issue(issue_id, native_owner.cfg.tracker.project_slug)
                require(issue is not None and issue.id == issue_id, 'authority_handoff_issue_identity')
                author = item.get('review_of', {}).get(current.attempt_id)
                require(author in grant.attempts, 'authority_handoff_reviewer_identity')
                proof = self.remote.transport.request('/v1/review/read', {
                    'current': asdict(current.lease), 'author_attempt_id': author,
                    'review_attempt_id': current.attempt_id})
                candidate = proof['candidate']
                require(proof['fence'] == asdict(current.lease.fence) and digest(candidate) == proof['candidate_sha256']
                        and candidate['source'] == asdict(grant.source) and candidate['issue_id'] == issue.id
                        and candidate['scope_sha256'] == grant.scope_sha256, 'authority_original_handoff_review')
                expected = self._review_postimage(native_owner, issue, grant, candidate)
                require(self.verify_workspace(native_owner, issue, grant, review_postimage=expected) == path
                        and workspace_recovery_digest(path) == intent['workspace_sha256'],
                        'authority_original_handoff_workspace_changed')
                # The normal native publisher check also verifies current
                # Linear scope, state, human context and durable report.
                token = self._running.set((grant, current))
                try:
                    if await self.receive_publisher(native_owner, issue, grant, current, path):
                        await asyncio.to_thread(self.record_settled, grant, current, path)
                finally:
                    self._running.reset(token)
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
                continue

    def retain_settled(self, grant, claim, path):
        require(self._recipient_execution.get() is None, 'authority_recovery_later_stage_held')
        key = grant.claim(self.remote.identity).request_id
        original = self.original_lease(grant)
        require(original.fence == claim.lease.fence, 'authority_original_settlement_fence')
        _preserve(path / '.git/uif-original-effects', key + '.settled', wire(asdict(original)))

    def record_settled(self, grant, claim, path):
        self.retain_settled(grant, claim, path)
        self.try_release(grant, path)

    def try_release(self, grant, path):
        require(self._recipient_execution.get() is None, 'authority_recovery_later_stage_held')
        key = grant.claim(self.remote.identity).request_id
        directory = path / '.git/uif-original-effects'
        pending = directory / (key + '.settled')
        complete = directory / (key + '.released')
        if complete.exists():
            return
        historical = directory / (key + '.historical-read-only-completion')
        if historical.exists() or historical.is_symlink():
            require(not pending.exists() and not pending.is_symlink(), 'authority_historical_marker_conflict')
            return self._try_release_historical(grant, path, key)
        if not pending.is_file():
            return
        receipt = directory / (key + '.received')
        receiving = directory / (key + '.receiving')
        item = self.installation()['assignments'][grant.scope.key.issue_id]
        no_write = directory / (key + '.read-only-completion')
        read_only = no_write.exists() or no_write.is_symlink()
        assess_original = directory / (key + '.assess-only-result')
        assess_only = assess_original.exists() or assess_original.is_symlink()
        require(not (read_only and assess_only), 'authority_no_write_completion_marker_conflict')
        if read_only or assess_only:
            # Cold reconciliation bypasses fresh verify_workspace(). A copy
            # at the same path cannot inherit this original's custody.
            binding = item['workspace_binding']
            info = path.stat()
            require(path.resolve(strict=True) == path and path.is_dir() and not info.st_mode & 0o077
                    and binding == {'original_claim_id': key, 'path': str(path),
                                    'device': info.st_dev, 'inode': info.st_ino},
                    'authority_read_only_workspace_binding')
        publisher_handoff = item.get('source_overlays') or receiving.exists()
        if publisher_handoff and not receipt.exists():
            return
        require(pending.resolve(strict=True) == pending and pending.stat().st_size <= 4096,
                'authority_retained_lease_path')
        lease = _lease(decode(pending.read_bytes(), limit=4096))
        require(lease.fence == self.original_lease(grant).fence,
                'authority_release_original_fence')
        if publisher_handoff:
            # Cold recovery can already have both .received and .settled and
            # skip receive_pending. Validate the protected original again at
            # the final release boundary, before any authority mutation.
            with _handoff_directory(directory) as fd:
                raw = _retained_handoff_bytes(fd, receiving.name, 8192)
                received = _retained_handoff_bytes(fd, receipt.name, 8192)
            intent = decode(raw, limit=8192)
            require(raw == wire(intent) and received == raw
                    and intent['issue_id'] == grant.scope.key.issue_id
                    and intent['scope_sha256'] == grant.scope_sha256
                    and intent['attempt_id'] in grant.attempts
                    and intent['fence'] == asdict(lease.fence)
                    and workspace_recovery_digest(path) == intent['workspace_sha256'],
                    'authority_received_handoff_changed')
        if read_only:
            # A restart between the two durable writes must restore the native
            # settlement first, not release a still-running local original.
            from .read_only_settlement import accepted_completion
            with _handoff_directory(directory) as fd:
                expected = _retained_handoff_bytes(fd, no_write.name, 64).decode('ascii')
            pinned_sha(expected)
            settlement_path = path / '.stokowski/settlement.json'
            if not settlement_path.is_file():
                return
            require(settlement_path.resolve(strict=True) == settlement_path,
                    'authority_read_only_settlement_path')
            with settlement_path.open('rb') as stream:
                record = decode(stream.read(512 * 1024 + 1), limit=512 * 1024)
            if (type(record) is not dict or record.get('phase') != 'complete'
                    or record.get('kind') != 'worker' or record.get('state') != 'investigate'
                    or record.get('original_status') != 'succeeded' or record.get('report_posted') is not False
                    or record.get('attempted') or record.get('publication_event')
                    or record.get('issue_id') != grant.scope.key.issue_id
                    or record.get('scope_sha256') != grant.scope_sha256
                    or record.get('session_id') not in grant.attempts
                    or record.get('no_write_completion_sha256') != expected):
                return
            attested = self.remote.transport.request('/v1/completion/read',
                {'current': asdict(lease)}, allow_absent=True)
            require(accepted_completion(attested, lease.fence, expected),
                    'authority_read_only_completion_changed')
        if assess_only:
            # The retained marker may have survived a crash before Native's
            # terminal settlement write. Never use generic release in this lane.
            from .assess_only_completion import render
            from .read_only_settlement import accepted_completion
            settlement_path = path / '.stokowski/settlement.json'
            if not settlement_path.is_file():
                return
            with _handoff_directory(directory) as fd:
                raw = _retained_handoff_bytes(fd, assess_original.name, 512 * 1024)
            packet = render(raw, sha256(raw).hexdigest(), asdict(lease))
            retained = decode(raw, limit=512 * 1024)
            attestation = packet['attestation']
            expected = packet['completion']['receipt_sha256']
            require(settlement_path.resolve(strict=True) == settlement_path,
                    'authority_assess_only_settlement_path')
            with settlement_path.open('rb') as stream:
                record = decode(stream.read(512 * 1024 + 1), limit=512 * 1024)
            failed = 'failure' in retained
            if (type(record) is not dict or record.get('assess_only') is not True
                    or record.get('phase') != 'complete' or record.get('kind') != 'worker'
                    or record.get('state') != 'assess'
                    or record.get('issue_id') != grant.scope.key.issue_id
                    or record.get('scope_sha256') != grant.scope_sha256
                    or record.get('session_id') != attestation['attempt_id']
                    or grant.attempts != (attestation['attempt_id'],)
                    or attestation['claim_request_id'] != key
                    or attestation['grant_sha256'] != grant.expected_grant_sha256
                    or record.get('run') != attestation['run']
                    or record.get('provider_intent') != retained['intent']
                    or record.get('provider_receipt') != retained.get('provider_receipt')
                    or record.get('assessment_terminal_failure') != retained.get('failure')
                    or (record.get('result_text') or None) != retained.get('result_text')
                    or record.get('original_status') != ('failed' if failed else 'succeeded')
                    or record.get('report_posted') is not False or record.get('attempted')
                    or record.get('expected_report_body') is not None
                    or record.get('publication_event') or record.get('target') or record.get('event')
                    or record.get('assess_only_completion_sha256') != expected):
                return
            attested = self.remote.transport.request('/v1/completion/read',
                {'current': asdict(lease)}, allow_absent=True)
            require(accepted_completion(attested, lease.fence, expected),
                    'authority_assess_only_completion_changed')
            receipt = self.remote.release(Completion(lease.fence, True, expected))
        else:
            receipt = self.remote.release_verified(lease)
        if receipt is not None:
            _retain_handoff_original(directory, complete.name, wire(asdict(receipt)), 8192)
            if grant.scope.key.issue_id in self._normal_deliveries:
                from ..stokowski_normal_delivery_native import retire
                retire(self, grant.scope.key.issue_id, receipt)
        return receipt

    def receive_late_completions(self, native_owner):
        project = native_owner.project_name
        # Called from the existing native reconciliation tick. A controller
        # completion fact can arrive after the worker has already settled.
        # The native issue selector remains the only allocator.
        config = self.installation()
        assignments = config['assignments']
        pending_items = getattr(assignments, 'pending_release_items', None)
        candidates = pending_items(project, native_owner.running) if pending_items else assignments.items()
        for issue_id, item in candidates:
            if issue_id in native_owner.running or item.get('project', 'OffMenu') != project:
                continue
            try:
                grant = self.assignment(project, issue_id, item['scope_sha256'])
                if grant is None:
                    continue
                candidate = Path(item['workspace_binding']['path'])
                root = config['workspace_root'] if project == 'OffMenu' else item['workspace_root']
                require(candidate.parent == Path(root) and candidate == candidate.resolve(),
                        'authority_completion_workspace')
                self.try_release(grant, candidate)
            except (OSError, ValueError, KeyError, RuntimeError):
                continue

    def current(self, issue_id):
        pair = self._running.get()
        require(pair is not None and pair[0].scope.key.issue_id == issue_id, 'authority_native_context')
        grant, original = pair
        recipient = self._recipient_execution.get()
        if recipient is None:
            require(self.assignment(original.project, issue_id, grant.scope_sha256) == grant,
                    'authority_native_grant_changed')
        else:
            recipient.require_actor()
            require(original == recipient.claim, 'authority_recovery_selected_original_changed')
        claim = self.remote.read_claim(original.project, original.attempt_id, True)
        require(claim is not None and claim.lease.fence == original.lease.fence
                and (recipient is None or claim.attempt_id == original.attempt_id)
                and self.remote.clock().timestamp() < claim.lease.expires_at, 'authority_original_lease_changed')
        if recipient is not None:
            # Initial recipient dispatch never extends its verified entry window.
            return claim
        # Renew only the same still-live lease, under its original CAS request.
        # The receiver refuses release/replacement until earlier effects settle.
        remaining = claim.lease.expires_at - self.remote.clock().timestamp()
        lease_id = claim.lease.fence.lease_id
        if remaining < 100 and time.monotonic() >= self._renew_after.get(lease_id, 0):
            self._renew_after[lease_id] = time.monotonic() + min(15, max(0.5, remaining / 4))
            try:
                claim = self.remote.renew(claim)
            except Hold:
                # A short but valid lease can already end at its registered
                # grant's maximum. Only a fresh authenticated read gives use.
                claim = self.remote.read_claim(original.project, original.attempt_id, True)
                require(claim is not None and claim.lease.fence == original.lease.fence
                        and self.remote.clock().timestamp() < claim.lease.expires_at,
                        'authority_renewal_unavailable')
        return claim

    def _installed_provider_discovery(self):
        if self._provider_discovery is not None:
            return self._provider_discovery
        # Only the already installed fixed Workers AI clients have a proven
        # endpoint in this composition. No caller paths, creds, or URL plans.
        client_source = files(workers_ai_client.__package__).joinpath('client.py')
        build = sha256(client_source.read_bytes()).hexdigest()
        adapters = []
        for name, exact in self.remote.routes.items():
            route = ProviderRoute(
                'workers-ai-' + name.lower(), 'cloudflare', 'workers-ai', exact.model,
                build, digest({'provider': 'cloudflare', 'account_id': exact.account_id}),
                exact.credential_epoch_sha256, digest(asdict(exact)),
                self.remote.workspace_id, self.remote.project_id, 'maldous/offmenu',
                frozenset({'author'} if name == 'OffMenu' else {'review'}),
            )

            async def observe(selected=exact):
                def current():
                    receipt = self.remote.read_usage(selected)
                    require(self.remote.verify_usage(self.remote.quota_issuer, receipt) is True,
                            'authority_quota_observation_not_authenticated')
                    if current_usage_evidence(selected, receipt.projection, now=self.remote.clock()):
                        return receipt
                    return None
                return await _read_provider_thread(current)

            def project(receipt, request, fixed=route, selected=exact):
                now = self.remote.clock()
                proof = receipt.projection
                deadline = min(proof.valid_until, now + timedelta(seconds=90))
                reported = _current_reservations(receipt, now)
                ready = _preview_request_capacity(selected, receipt, now=now, deadline=deadline)
                classification = ('hard-quota' if reported is not None and reported.ceiling_breached else
                                  'available' if ready else
                                  'soft-quota' if reported is not None else 'unknown')
                return RouteAvailability(fixed, request, classification,
                    proof.covered_through.timestamp(), proof.valid_until.timestamp(),
                    receipt.receipt_sha256, ready, ready, ready)

            def describe(receipt, *, now, selected=exact):
                if type(receipt) is not AccountUsageReceipt or receipt.projection.route != selected:
                    return None, 'quota-evidence-invalid', None, None
                proof = receipt.projection
                current = datetime.fromtimestamp(now, UTC)
                reset = proof.covered_through.replace(hour=0, minute=0, second=0,
                                                      microsecond=0) + timedelta(days=1)
                expires = min(reset, proof.valid_until, proof.covered_through + MAX_EVIDENCE_AGE)
                snapshot = {
                    'receipt_sha256': receipt.receipt_sha256,
                    'covered_through_epoch_seconds': proof.covered_through.timestamp(),
                    'coverage_age_seconds': (current - proof.covered_through).total_seconds(),
                    'expires_at_epoch_seconds': expires.timestamp(),
                    'resets_at_epoch_seconds': reset.timestamp(),
                    'metadata_state': 'stale',
                }
                if not current_usage_evidence(selected, proof, now=current):
                    return snapshot, 'quota-evidence-stale', None, None
                snapshot.update(
                    metadata_state='current', account_usage_upper_millineurons=proof.upper,
                    outside_gap_upper_millineurons=proof.gap_upper,
                )
                maximum = MODEL_RESERVATIONS.get(selected.model)
                if maximum is None:
                    return snapshot, 'model-request-ceiling-unavailable', None, None
                reported = _current_reservations(receipt, current)
                if reported is not None:
                    debt = reported.debt_millineurons
                    reservations = {'unit': 'millineurons', 'amount': debt,
                                    'observed_at_epoch_seconds': reported.observed_at}
                    amount = 0 if reported.ceiling_breached else max(
                        0, LIMIT_MILLINEURONS - 1 - proof.upper - proof.gap_upper - debt)
                    headroom = {**reservations, 'amount': amount}
                    hold = ('budget-ceiling-breached' if reported.ceiling_breached else
                            'quota-ceiling' if amount < maximum else 'task-admission-unchecked')
                    return snapshot, hold, headroom, reservations
                hold = ('quota-ceiling' if proof.upper + proof.gap_upper + maximum >= LIMIT_MILLINEURONS
                        else 'reservation-headroom-unverified')
                return snapshot, hold, None, None

            adapters.append(Adapter(route, observe, project, describe=describe))
        if self._openrouter_text is not None:
            adapters.append(self._openrouter_text[1])

        async def observe_codex():
            return await _read_provider_thread(lambda: self._codex_metadata.read(
                lambda: int(self.remote.clock().timestamp())))

        # The existing launcher candidate is visible even if the installer has
        # no trusted no-refresh metadata port. Only Workers AI owns senders here.
        codex = MetadataAdapter('codex-app-server',
            observe_codex if self._codex_metadata is not None else None, describe_codex_metadata)
        self._provider_discovery = NormalProviderDiscovery(tuple(adapters),
            clock=lambda: self.remote.clock().timestamp(), interval=20, timeout=8,
            diagnostics=join_candidate_diagnostics((codex,), tuple(adapters)))
        return self._provider_discovery

    def _discovered_preview(self, name, timeout):
        # Scope-free candidate capacity only. The actual admitted attempt and
        # physical send each re-read authenticated, lease-bounded evidence.
        if self._provider_discovery is None:
            return None
        receipt = self._provider_discovery.observed('workers-ai-' + name.lower())
        if receipt is None:
            return None
        now = self.remote.clock()
        proof = receipt.projection
        route = self.remote.routes[name]
        deadline = now.replace(microsecond=0) + timedelta(seconds=int(timeout))
        if not now < deadline or not _preview_request_capacity(route, receipt, now=now, deadline=deadline):
            return None
        return FreeAdmissionWindow(deadline, {'OffMenu': proof})

    def usage(self, timeout):
        permit = self._recipient_execution.get()
        if permit is not None:
            permit.require_actor('turn', delegate_only=True)
        # SharedFreePorts binds its request deadline to the current live lease
        # again at send. Never reserve a 600-second request on a 300-second lease.
        timeout = min(timeout, 90)
        pair = self._running.get()
        names = self.remote.account_ports.keys()
        if pair:
            claim = self.current(pair[0].scope.key.issue_id)
            names = [self.attempt_account(pair[0], claim.attempt_id)]
            timeout = min(timeout, claim.lease.expires_at - int(self.remote.clock().timestamp()) - 1)
        windows = {}
        for name in names:
            try:
                if pair is None and self._provider_discovery is not None and self._provider_discovery.active:
                    preview = self._discovered_preview(name, timeout)
                    if preview is not None:
                        windows[name] = preview
                else:
                    windows[name] = self.remote.account_ports[name].read_account_usage(timeout)
            except BudgetRefused:
                continue
        if not windows:
            raise BudgetRefused('No independently verified account evidence for this attempt')
        return FreeAdmissionWindow(min(w.request_not_after for w in windows.values()),
            {name: w.usage_snapshots['OffMenu'] for name, w in windows.items()})

    def attempt_account(self, grant, attempt):
        reviewed = self.installation()['assignments'][grant.scope.key.issue_id].get('review_of', {})
        if attempt in reviewed:
            require('UIF' in self.remote.routes and reviewed[attempt] in grant.attempts
                    and reviewed[attempt] != attempt, 'authority_distinct_reviewer_unavailable')
            return 'UIF'
        return 'OffMenu'

    def open_fenced(self, call):
        permit = self._recipient_execution.get()
        if permit is not None:
            permit.require_actor('turn', delegate_only=True)
        pair = self._running.get()
        require(pair is not None and call.attempt_id == pair[1].attempt_id, 'authority_current_attempt')
        name = self.attempt_account(pair[0], call.attempt_id)
        return self.remote.account_ports[name].open_fenced_connection(call)


    def managed_codex_ready(self, seconds, *, model, issue_id=None, attempt_id=None):
        if self.managed_codex is None:
            return False
        from .stock_codex import StockCodexBinding
        now = self.remote.clock()
        reservation = self._managed_codex_reservation.get()
        if type(self.managed_codex) is StockCodexBinding and reservation is not None:
            if type(issue_id) is not str or type(attempt_id) is not str:
                return False
            return self.managed_codex.reservation_ready(
                reservation, seconds, model=model, issue_id=issue_id,
                attempt_id=attempt_id) is not None
        return self.managed_codex.ready(now, seconds, model=model) is not None

    def reserve_managed_codex_dispatch(self, issue, attempt_id, seconds, *, model):
        """Take the one stock launch place before Native registers its task.

        The returned private capability is consumed only by the inherited
        dispatch context.  It is not provider allowance: Stock Codex still
        verifies its authenticated account and effective profile at send.
        """
        from .stock_codex import StockCodexBinding
        if type(self.managed_codex) is not StockCodexBinding:
            return None
        return self.managed_codex.reserve_dispatch(self.remote.clock(), seconds,
                                                   model=model, issue_id=issue.id,
                                                   attempt_id=attempt_id)

    def release_managed_codex_dispatch(self, reservation):
        from .stock_codex import StockCodexBinding
        if type(self.managed_codex) is not StockCodexBinding:
            return False
        return self.managed_codex.release_dispatch(reservation)

    @contextmanager
    def managed_codex_dispatch_context(self, reservation):
        """Carry one pre-registration stock reservation into its worker task."""
        token = self._managed_codex_reservation.set(reservation)
        try:
            yield
        finally:
            self._managed_codex_reservation.reset(token)

    def _managed_codex_original(self, issue_id, attempt_id):
        item = self.installation()['assignments'].get(issue_id)
        if item is None:
            return None, None
        workspace = Path(item['workspace_binding']['path'])
        original = digest({'kind': 'uif.native-codex-turn/1', 'issue_id': issue_id, 'attempt_id': attempt_id})
        return workspace / '.git/uif-original-effects', original

    async def _verify_protected_ordinary_start(self, owner, issue, state, run):
        """Recheck the specific protected no-write worker before its prologue."""
        pair = self._running.get()
        if (pair is None or pair[0].expected_grant_sha256 is None or state != 'investigate'
                or self._recipient_execution.get() is not None or self._fresh_assessment.get() is not None):
            return None
        grant, claim = pair
        attempt = owner.running.get(issue.id)
        task = asyncio.current_task()
        stage = owner._states_for(issue).get(state)
        from .stock_codex import StockCodexBinding
        # A dynamic no-write owner grant is provider-neutral. Re-read that
        # exact protected leaf before allowing its prologue; never infer one
        # from the workflow runner, roster availability or a tracker state.
        admitted = await asyncio.to_thread(self.ordinary_admissions,
            owner.project_name, issue.id, grant.scope_sha256)
        dynamic = admitted == {state: {
            'project': owner.project_name, 'scope_sha256': grant.scope_sha256,
            'attempt': claim.attempt_id, 'read_paths': [], 'write_roots': []}}

        def same_owner():
            return ((dynamic or type(self.managed_codex) is StockCodexBinding)
                    and claim.project == owner.project_name and grant.scope.key.issue_id == issue.id
                    and stage is not None and stage.type == 'agent'
                    and (type(stage.runner) is str and bool(stage.runner) if dynamic else stage.runner == 'codex')
                    and stage.session == 'fresh' and owner._states_for(issue).get(state) == stage
                    and stage.permission_mode == 'plan' and not stage.publication and not stage.admission_review
                    and not getattr(getattr(stage, 'hooks', None), 'on_stage_enter', None)
                    and attempt is not None and attempt.state_name == state
                    and attempt.attempt in (None, 0) and attempt.session_id in (None, claim.attempt_id)
                    and owner.running.get(issue.id) is attempt and owner._tasks.get(issue.id) is task
                    and owner._issue_state_runs.get(issue.id, 1) == run)

        require(same_owner(), 'authority_ordinary_start_owner')
        require(await asyncio.to_thread(self.current_no_write, claim)
                and same_owner(), 'authority_ordinary_start_no_write')
        current = await asyncio.to_thread(self.current, issue.id)
        require(current.lease.fence == claim.lease.fence and current.attempt_id == claim.attempt_id
                and same_owner(), 'authority_ordinary_start_owner_changed')
        path = await asyncio.to_thread(self.verify_workspace, owner, issue, grant)
        require(same_owner(), 'authority_ordinary_start_owner_changed')
        return grant, claim, path

    async def skip_protected_ordinary_bootstrap(self, owner, path):
        scope = self._review_checkpoint_context.get()
        pair = self._running.get()
        if pair is None or pair[0].expected_grant_sha256 is None:
            return False
        require(scope is not None, 'authority_ordinary_bootstrap_owner')
        selected, issue, record = scope
        require(selected is owner and record == {
                    'project': owner.project_name, 'scope_sha256': pair[0].scope_sha256,
                    'attempt': pair[1].attempt_id, 'read_paths': [], 'write_roots': []},
                'authority_ordinary_bootstrap_owner')
        verified = await self._verify_protected_ordinary_start(
            owner, issue, 'investigate', owner._issue_state_runs.get(issue.id, 1))
        require(verified is not None and verified[2] == path, 'authority_ordinary_bootstrap_workspace')
        # Source is already exact, and there is no scoped dependency operation
        # for this read-only investigation.
        return True

    async def announce_protected_ordinary_start(self, owner, issue, state, run):
        """Keep first no-write investigation tracking in its original's custody."""
        verified = await self._verify_protected_ordinary_start(owner, issue, state, run)
        if verified is None:
            return False
        grant, claim, path = verified
        original_id = grant.claim(self.remote.identity).request_id
        receipt = {'schema': 'uif.native-ordinary-start/1', 'fence': asdict(claim.lease.fence),
                   'attempt_id': claim.attempt_id, 'state': state, 'run': run}
        _retain_handoff_original(path / '.git/uif-original-effects', original_id + '.ordinary-start',
                                 wire(receipt), 8192)
        # This is deliberately not a Linear comment or an announcement-cache hit.
        return True

    def _ordinary_read_only_candidate(self, owner, issue, attempt):
        """Select a local ordinary worker only; never turn a publish stage into no-write."""
        from .stock_codex import StockCodexBinding

        if (type(self.managed_codex) is not StockCodexBinding
                or attempt.state_name != 'investigate' or self._recipient_execution.get() is not None
                or self._fresh_assessment.get() is not None):
            return False
        item = self.installation()['assignments'].get(issue.id)
        state = owner._states_for(issue).get(attempt.state_name)
        return bool(item and state is not None and not state.publication and not state.admission_review
                    and not item.get('fresh_assessment') and not item.get('write_roots')
                    and not item.get('source_overlays') and not item.get('review_of', {}).get(attempt.session_id)
                    and self.managed_codex_original_retained(issue.id, attempt.session_id))

    def ordinary_read_only_context(self, owner, issue, attempt):
        pair = self._running.get()
        if pair is None or not self._ordinary_read_only_candidate(owner, issue, attempt):
            return None
        grant, original = pair
        require(grant.scope.key.issue_id == issue.id and original.attempt_id == attempt.session_id
                and owner.running.get(issue.id) is attempt,
                'authority_read_only_owner')
        return grant, original

    def install_ordinary_native_broker(self, *, projects, approved_scope, observe_source=None, timeout=5):
        """Install the separately approved live Native evidence provider."""
        from .ordinary_native_source import NativeEvidenceBroker

        broker = NativeEvidenceBroker(composition=self, projects=projects,
                                      approved_scope=approved_scope, observe_source=observe_source,
                                      timeout=timeout)
        require(self._ordinary_native_broker is None, 'ordinary_native_broker_replaced')
        self._ordinary_native_broker = broker
        self._ordinary_completion_recovery_enabled = True
        return broker

    def register_ordinary_native_owner(self, owner):
        """Attach one started enrolled project owner to the installed broker."""
        require(self._ordinary_native_broker is not None, 'ordinary_native_broker_unconfigured')
        self._ordinary_native_broker.register_owner(owner)
        if self._ordinary_pool_review_preparer is not None and owner.project_name in ('UIF', 'OffMenu'):
            self.register_ordinary_pool_review_preparer(owner, self._ordinary_pool_review_preparer)

    def install_ordinary_pool_review_preparer(self, prepare):
        """Attach selected Native Pool preparation before project owners start."""
        require(callable(prepare) and self._ordinary_pool_review_preparer is None,
                'authority_ordinary_review_preparer_binding')
        self._ordinary_pool_review_preparer = prepare

    def ordinary_native_broker(self):
        require(self._ordinary_native_broker is not None, 'ordinary_native_broker_unconfigured')
        return self._ordinary_native_broker

    def retain_ordinary_completion_candidate(self, owner, issue, attempt, grant, original):
        """Retain one exact current no-write original for the role readers."""
        from .ordinary_completion_recovery import NativeCompletionCandidate

        pair = self.ordinary_read_only_context(owner, issue, attempt)
        require(pair is not None and pair[0] is grant and pair[1] is original
                and owner.running.get(issue.id) is attempt
                and original.project == owner.project_name
                and original.attempt_id == attempt.session_id
                and grant.attempts == (attempt.session_id,),
                'authority_ordinary_completion_current')
        key = grant.claim(self.remote.identity).request_id
        candidate = NativeCompletionCandidate(owner, issue, attempt, grant, original)
        with self._ordinary_completion_lock:
            # Finished attempts are no longer live custody. Prune only by the
            # native owner's in-memory identity/state; do not consult a ledger
            # or manufacture a historical candidate to refill this registry.
            self._ordinary_completion_candidates = {
                current_key: current for current_key, current
                in self._ordinary_completion_candidates.items()
                if (current.owner.running.get(current.issue.id) is current.attempt
                    and isinstance(getattr(current.attempt, 'settlement_record', None), dict)
                    and current.attempt.settlement_record.get('phase') == 'report-unknown')
            }
            existing = self._ordinary_completion_candidates.get(key)
            # A new settlement task reconstructs the same grant and can
            # observe a renewed lease. Keep the live owner and attempt fixed,
            # and advance only the lease of the exact retained fence.
            require(existing is None
                    or (existing.owner is owner and existing.issue.id == issue.id
                        and existing.attempt is attempt and existing.grant == grant
                        and existing.original.project == original.project
                        and existing.original.attempt_id == original.attempt_id
                        and existing.original.lease.fence == original.lease.fence
                        and existing.original.lease.expires_at <= original.lease.expires_at),
                    'authority_ordinary_completion_original_changed')
            require(existing is not None or len(self._ordinary_completion_candidates) < 64,
                    'authority_ordinary_completion_capacity')
            self._ordinary_completion_candidates[key] = candidate

    def read_current_ordinary_completion(self, limit, cursor=None):
        """Return only current in-memory Native completion candidates."""
        from .ordinary_completion_recovery import CompletionRecoveryPage
        from ..quota_handoff import token

        require(type(limit) is int and 1 <= limit <= 64, 'authority_ordinary_completion_limit')
        if cursor is not None:
            token(cursor)
        with self._ordinary_completion_lock:
            keys = tuple(sorted(self._ordinary_completion_candidates))
            start = 0
            if cursor is not None:
                require(cursor in self._ordinary_completion_candidates,
                        'authority_ordinary_completion_cursor')
                start = keys.index(cursor) + 1
            selected = keys[start:start + limit]
            return CompletionRecoveryPage(tuple(self._ordinary_completion_candidates[key]
                                                for key in selected),
                                          keys[start + limit - 1]
                                          if start + limit < len(keys) else None)

    def validate_ordinary_completion_wake(self, owner, signal):
        """Read the exact local notice and active attempt before scheduling a wake."""
        require(type(signal) is OrdinaryCompletionSignal and signal.project == owner.project_name,
                'authority_ordinary_completion_wake_scope')
        with self._ordinary_completion_lock:
            candidate = self._ordinary_completion_candidates.get(signal.claim_request_id)
        require(candidate is not None and candidate.owner is owner,
                'authority_ordinary_completion_wake_current')
        issue, attempt, grant, original = (candidate.issue, candidate.attempt,
                                           candidate.grant, candidate.original)
        record = getattr(attempt, 'settlement_record', None)
        require(owner.running.get(issue.id) is attempt and attempt.status == 'settling'
                and isinstance(record, dict) and record.get('phase') == 'report-unknown'
                and record.get('issue_id') == issue.id == signal.fence.scope.key.issue_id
                and record.get('session_id') == attempt.session_id == signal.attempt_id
                and record.get('run') == signal.run and record.get('scope_sha256') == signal.scope_sha256
                and grant.expected_grant_sha256 == signal.grant_sha256
                and grant.scope_sha256 == signal.scope_sha256
                and original.lease.fence == signal.fence,
                'authority_ordinary_completion_wake_current')
        workspace = owner._settlement_path(issue)
        original_directory, _ = self._managed_codex_original(issue.id, signal.attempt_id)
        require(original_directory == workspace / '.git/uif-original-effects'
                and observe_ordinary_completion_signal(workspace, signal) is not None,
                'authority_ordinary_completion_wake_notice')
        return candidate

    def resolve_current_ordinary_result(self, signal):
        """Return a protected result only for the exact current live signal."""
        from .ordinary_review_evidence import ProtectedOrdinaryResult

        require(type(signal) is OrdinaryCompletionSignal,
                'authority_ordinary_completion_signal')
        with self._ordinary_completion_lock:
            candidate = self._ordinary_completion_candidates.get(signal.claim_request_id)
        if candidate is None:
            return None
        try:
            observed = self.read_only_completion_inputs(
                candidate.owner, candidate.issue, candidate.attempt,
                candidate.grant, candidate.original, evidence_for=signal)
        except (Hold, OSError, KeyError):
            # The exact retained original can be transiently incomplete or
            # unavailable.  Do not inspect unrelated candidates to answer an
            # exact signal request.
            return None
        require(type(observed) is ProtectedOrdinaryResult and observed.retained_signal == signal,
                'authority_ordinary_completion_result')
        return observed

    def register_ordinary_pool_review_preparer(self, owner, prepare):
        """Attach one installed Pool-owner review preparer to its live owner.

        The callback receives one typed in-process preparation only after
        Native has selected and revalidated its private workspace.  It is not
        an RPC callback and cannot be selected by a reviewer or controller.
        """
        project = getattr(owner, 'project_name', None)
        pool = getattr(owner, 'pool', None)
        require(type(project) is str and bool(project) and pool is not None
                and callable(getattr(pool, 'is_paused', None)) and callable(prepare),
                'authority_ordinary_review_preparer_binding')
        with self._ordinary_completion_lock:
            prior = self._ordinary_review_preparers.get(project)
            require(prior is None or prior == (owner, prepare),
                    'authority_ordinary_review_preparer_changed')
            self._ordinary_review_preparers[project] = (owner, prepare)

    def prepare_current_ordinary_review(self, signal, request):
        """Give the registered Pool owner exact live Native review inputs.

        This does not reserve capacity, launch a role, or issue approval.  It
        verifies the current claim and source checkout immediately before and
        after the local producer runs, so a stale completion, changed claim,
        or caller-provided workspace cannot create a prepared review.
        """
        from .ordinary_completion_recovery import NativeCompletionCandidate
        from .ordinary_guarded_evaluator import PreparedGuardedEvaluation
        from .ordinary_review_evidence import ProtectedOrdinaryResult
        from .ordinary_review_worker import ReviewEvaluationRequest
        from .ordinary_native_source import NativeReviewPreparation

        require(type(signal) is OrdinaryCompletionSignal and type(request) is ReviewEvaluationRequest
                and request.signal == signal, 'authority_ordinary_review_preparer_request')
        with self._ordinary_completion_lock:
            candidates = tuple(self._ordinary_completion_candidates.values())
        for candidate in candidates:
            require(type(candidate) is NativeCompletionCandidate,
                    'authority_ordinary_review_preparer_candidate')
            owner, issue, attempt, grant, original = (candidate.owner, candidate.issue,
                candidate.attempt, candidate.grant, candidate.original)
            if (getattr(owner, 'project_name', None), getattr(attempt, 'session_id', None)) != (
                    signal.project, signal.attempt_id):
                continue
            try:
                current = self.read_only_completion_inputs(owner, issue, attempt, grant, original,
                                                           evidence_for=signal)
                require(type(current) is ProtectedOrdinaryResult
                        and current.retained_signal == signal,
                        'authority_ordinary_review_preparer_current')
                active = self.remote.read_claim(owner.project_name, attempt.session_id, True)
                # ``current()`` may renew this exact claim while the author
                # turn is running.  The retained completion is still tied to
                # the immutable original fence, but its expiry is necessarily
                # different after renewal.  Do not turn that same-claim
                # renewal into a pre-Pool hold; a different fence or attempt
                # remains ineligible.
                require(type(active) is NativeClaim
                        and active.project == original.project
                        and active.attempt_id == original.attempt_id
                        and active.lease.fence == original.lease.fence
                        and active.lease.fence == signal.fence
                        and self.remote.clock().timestamp() < active.lease.expires_at
                        and owner.running.get(issue.id) is attempt
                        and grant.source == signal.fence.source and grant.scope == signal.fence.scope,
                        'authority_ordinary_review_preparer_claim')
                with self._ordinary_completion_lock:
                    registered = self._ordinary_review_preparers.get(owner.project_name)
                require(registered is not None and registered[0] is owner
                        and owner.pool is not None and not owner.pool.is_paused(owner.project_name),
                        'authority_ordinary_review_preparer_pool')
                # The path originates only from the checked Native workspace
                # selector, never request bytes or an endpoint packet.
                workspace = self.verify_workspace(owner, issue, grant)
                preparation = NativeReviewPreparation(request, current, signal, grant.source,
                    digest(asdict(grant.source)), active, workspace, workspace_recovery_digest(workspace))
                prepared = registered[1](preparation)
                require(type(prepared) is PreparedGuardedEvaluation and prepared.evaluation == request,
                        'authority_ordinary_review_preparer_result')
                # A provider/role producer is allowed no stale handoff: recheck
                # the exact result and active lease after it has prepared.
                require(self.read_only_completion_inputs(owner, issue, attempt, grant, original,
                                                         evidence_for=signal) == current
                        and self.remote.read_claim(owner.project_name, attempt.session_id, True) == active
                        and owner.running.get(issue.id) is attempt
                        and self.verify_workspace(owner, issue, grant) == workspace,
                        'authority_ordinary_review_preparer_changed')
                return prepared
            except Hold:
                continue
        raise Hold('authority_ordinary_review_preparer_unavailable')

    def _historical_no_write_fence(self, grant, fence):
        identity = self.remote.identity
        require(fence.scope == grant.scope and fence.source == grant.source
                and fence.coordinator_epoch == grant.expected_coordinator_epoch
                and (fence.owner_session, fence.authority_id, fence.deployment_sha256, fence.policy_sha256)
                 == (identity.session_id, identity.authority_id, identity.deployment_sha256, identity.policy_sha256),
                'authority_historical_fence_changed')

    def _historical_no_write_read(self, grant, fence, attempt_id):
        self._historical_no_write_fence(grant, fence)
        require(attempt_id in grant.attempts, 'authority_historical_attempt_changed')
        key = grant.claim(self.remote.identity).request_id
        raw = self.remote.transport.request('/v1/completion/historical/read',
            {'fence': asdict(fence), 'attempt_id': attempt_id, 'claim_request_id': key}, allow_absent=True)
        if raw is None:
            return None
        require(type(raw) is dict and raw.keys() == {'lease', 'completion', 'control_epoch'}
                and type(raw['control_epoch']) is int and raw['control_epoch'] >= fence.coordinator_epoch,
                'authority_historical_completion_shape')
        lease = _lease(raw['lease'])
        require(raw['lease'] == asdict(lease) and lease.fence == fence,
                'authority_historical_lease_changed')
        return lease, raw['completion'], raw['control_epoch']

    def _historical_no_write_inputs(self, owner, issue, attempt):
        from ..shared_issue_coordinator import _fence
        from .read_only_settlement import accepted_completion

        record = getattr(attempt, 'settlement_record', None)
        require(self._running.get() is None and owner.running.get(issue.id) is attempt
                and type(record) is dict and record.get('issue_id') == issue.id
                and record.get('state') == attempt.state_name and record.get('session_id') == attempt.session_id
                and record.get('run') == owner._issue_state_runs.get(issue.id, 1)
                and record.get('phase') == 'report-unknown' and self._ordinary_read_only_candidate(owner, issue, attempt),
                'authority_historical_original_unverified')
        grant = self.assignment(owner.project_name, issue.id, record.get('scope_sha256'))
        item = self.installation()['assignments'][issue.id]
        require(grant is not None and attempt.session_id in grant.attempts and grant.previous is None
                and not any(item.get(key) for key in ('publisher', 'publisher_target', 'recipient_original')),
                'authority_historical_assignment_unverified')
        path = self.verify_workspace(owner, issue, grant)
        directory, original_id = self._managed_codex_original(issue.id, attempt.session_id)
        require(directory == path / '.git/uif-original-effects', 'authority_read_only_workspace')
        with _handoff_directory(directory) as fd:
            intent = decode(_retained_handoff_bytes(fd, original_id + '.codex-intent', 8192), limit=8192)
        fence = _fence(intent['fence'])
        observed = self._historical_no_write_read(grant, fence, attempt.session_id)
        if observed is None:
            return None
        lease, attested, control_epoch = observed
        checked, expected = self.read_only_completion_inputs(owner, issue, attempt, grant,
            NativeClaim(owner.project_name, attempt.session_id, lease))
        require(checked == path and accepted_completion(attested, fence, expected),
                'authority_historical_completion_changed')
        status = self.remote.status()
        realm = pinned_sha(status.get('installation_sha256'))
        require(status.get('commissioned_sha256') == realm and status.get('stopped') is False
                and status.get('coordinator_epoch') == control_epoch,
                'authority_historical_completion_epoch_changed')
        return grant, path, lease, expected, control_epoch

    async def settle_historical_read_only(self, owner, issue, attempt, logger):
        """Finish bookkeeping, never invoke the model or a report/publish transition."""
        record = attempt.settlement_record
        state = wire(record)
        observed = await asyncio.to_thread(self._historical_no_write_inputs, owner, issue, attempt)
        if observed is None:
            attempt.error = 'Historical result awaits exact independent acceptance; no model replay'
            return False
        require(await asyncio.to_thread(self._historical_no_write_inputs, owner, issue, attempt) == observed
                and owner.running.get(issue.id) is attempt and attempt.settlement_record is record
                and wire(record) == state, 'authority_historical_settlement_owner_changed')
        grant, path, lease, expected, control_epoch = observed
        key = grant.claim(self.remote.identity).request_id
        completion = Completion(lease.fence, True, expected)
        marker = {'lease': asdict(lease), 'attempt_id': attempt.session_id,
                  'completion': asdict(completion), 'control_epoch': control_epoch}
        _retain_handoff_original(path / '.git/uif-original-effects', key + '.historical-read-only-completion',
                                 wire(marker), 8192)
        record.update(phase='complete', no_write_completion_sha256=expected, historical_no_write=True)
        try:
            owner._save_settlement(issue, record)
        except Exception:
            record.pop('no_write_completion_sha256', None)
            record.pop('historical_no_write', None)
            record['phase'] = 'report-unknown'
            raise
        attempt.error = None
        attempt.status = 'succeeded'
        owner._finish_worker_bookkeeping(issue, attempt)
        try:
            await asyncio.to_thread(self.try_release, grant, path)
        except (Hold, OSError, ValueError, KeyError):
            logger.warning('Historical original settled; shared release pending for %s', issue.identifier)
        return True

    def _try_release_historical(self, grant, path, key):
        from .read_only_settlement import accepted_completion

        # A cold retry can bypass fresh workspace verification. Require the
        # commissioned private directory before reading its local evidence.
        binding = self.installation()['assignments'][grant.scope.key.issue_id]['workspace_binding']
        info = path.stat()
        require(path.resolve(strict=True) == path and path.is_dir() and not info.st_mode & 0o077
                and binding == {'original_claim_id': key, 'path': str(path),
                                'device': info.st_dev, 'inode': info.st_ino},
                'authority_historical_workspace_binding')
        directory = path / '.git/uif-original-effects'
        with _handoff_directory(directory) as fd:
            saved = _retained_handoff_bytes(fd, key + '.historical-read-only-completion', 8192)
        marker = decode(saved, limit=8192)
        require(saved == wire(marker) and type(marker) is dict
                and marker.keys() == {'lease', 'attempt_id', 'completion', 'control_epoch'}, 'authority_historical_marker')
        lease = _lease(marker['lease'])
        expected = pinned_sha(marker['completion']['receipt_sha256'])
        require(marker['lease'] == asdict(lease) and accepted_completion(marker['completion'], lease.fence, expected)
                and marker['attempt_id'] in grant.attempts and type(marker['control_epoch']) is int
                and marker['control_epoch'] >= lease.fence.coordinator_epoch, 'authority_historical_marker')
        self._historical_no_write_fence(grant, lease.fence)
        settlement = path / '.stokowski/settlement.json'
        if not settlement.is_file():
            return
        require(settlement.resolve(strict=True) == settlement, 'authority_historical_settlement_path')
        with settlement.open('rb') as stream:
            record = decode(stream.read(512 * 1024 + 1), limit=512 * 1024)
        if (type(record) is not dict or record.get('phase') != 'complete'
                or record.get('historical_no_write') is not True
                or record.get('kind') != 'worker' or record.get('state') != 'investigate'
                or record.get('report_posted') is not False or record.get('publication_event')
                or record.get('issue_id') != grant.scope.key.issue_id
                or record.get('scope_sha256') != grant.scope_sha256
                or record.get('session_id') != marker['attempt_id']
                or record.get('no_write_completion_sha256') != expected):
            return  # A journaled proof alone, including a crash before local commit, does not authorize release.

        request = self.remote.historical_release_request(Completion(lease.fence, True, expected))
        intent_name = key + '.historical-release-intent'
        def intent(realm):
            return {'installation_sha256': pinned_sha(realm), 'request': asdict(request),
                    'control_epoch': marker['control_epoch']}

        def observe_frozen():
            with _handoff_directory(directory) as fd:
                preimage = _retained_handoff_bytes(fd, intent_name, 8192)
            frozen = decode(preimage, limit=8192)
            realm = pinned_sha(frozen['installation_sha256'])
            require(preimage == wire(intent(realm)), 'authority_historical_release_intent_changed')
            return self.remote.observe_release_in_realm(request, realm)

        try:
            receipt = observe_frozen()
        except FileNotFoundError:
            # Only creator of the immutable send intent may transmit once. An
            # uncertain (or crashed) original thereafter can only be observed.
            observed = self._historical_no_write_read(grant, lease.fence, marker['attempt_id'])
            require(observed is not None and observed[0] == lease
                    and accepted_completion(observed[1], lease.fence, expected)
                    and observed[2] == marker['control_epoch'], 'authority_historical_completion_changed')
            status = self.remote.status()
            realm = pinned_sha(status.get('installation_sha256'))
            require(status.get('commissioned_sha256') == realm and status.get('stopped') is False
                    and status.get('coordinator_epoch') == marker['control_epoch'],
                    'authority_historical_release_realm')
            receipt = self.remote.observe_release_in_realm(request, realm)
            if receipt is None:
                journal = _retain_handoff_original(directory, intent_name, wire(intent(realm)), 8192)
                if journal.created:
                    receipt = self.remote.submit_journaled_historical_release(request, realm)
                else:
                    receipt = observe_frozen()
        if receipt is not None:
            _retain_handoff_original(directory, key + '.released', wire(asdict(receipt)), 8192)

    def current_no_write(self, claim):
        result = self.remote.transport.request('/v1/claim/no-write',
            {'fence': asdict(claim.lease.fence), 'attempt_id': claim.attempt_id})
        require(type(result) is dict and result.keys() == {'no_write'}
                and type(result['no_write']) is bool, 'authority_read_only_grant_observation')
        return result['no_write']

    def read_only_completion_inputs(self, owner, issue, attempt, grant, original, *, evidence_for=None):
        from .read_only_settlement import completion_digest, verified_native_result

        record = attempt.settlement_record
        run = record.get('run') if isinstance(record, dict) else None
        require(type(run) is int and 0 < run <= 2**53-1
                and record.get('kind') == 'worker' and record.get('phase') == 'report-unknown'
                and record.get('original_status') == 'succeeded' and record.get('report_posted') is False
                and not record.get('attempted') and not record.get('publication_event')
                and record.get('result_text') == attempt.result_text
                and record.get('scope_sha256') == grant.scope_sha256,
                'authority_read_only_unresolved_worker')
        path = self.verify_workspace(owner, issue, grant)
        directory, original_id = self._managed_codex_original(issue.id, attempt.session_id)
        fence = original.lease.fence
        require(directory == path / '.git/uif-original-effects', 'authority_read_only_workspace')
        with _handoff_directory(directory) as fd:
            intent_raw = _retained_handoff_bytes(fd, original_id + '.codex-intent', 8192)
            result_raw = _retained_handoff_bytes(fd, original_id + '.codex-result', 256 * 1024)
            intent_sha256, result_sha256 = verified_native_result(intent_raw, result_raw, fence,
                attempt.session_id, original_id, attempt.result_text)
            body = record.get('expected_report_body')
            operation = None
            if body is None:
                require(record.get('no_write_report_suppressed') is True,
                        'authority_read_only_report_disposition')
                report_id = self._linear_original_id(fence, attempt.session_id, '_publish_run_report', 'comment')
                try:
                    os.stat(report_id + '.linear', dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise Hold('authority_read_only_report_original_exists')
                disposition = {'kind': 'suppressed'}
            else:
                require(type(body) is str and bool(body) and 'no_write_report_suppressed' not in record,
                        'authority_read_only_report_disposition')
                operation = self._linear_operation(fence, attempt.session_id,
                    '_publish_run_report', 'comment', {'body': body})
                saved = _retained_handoff_bytes(fd, operation.original_id + '.linear', 8192)
                require(saved == wire(asdict(operation)), 'authority_read_only_report_original_changed')
                receipt = self.remote.transport.request('/v1/linear/receipt',
                    {'operation': asdict(operation)}, allow_absent=True)
                # AccessTransport maps only the authority's exact 404
                # original_absent response to None. An in-flight/unknown
                # existing row or a transport error is not absence.
                require(receipt is None, 'authority_read_only_report_not_absent')
                disposition = {'kind': 'exact-original-absent', 'operation_sha256': sha256(saved).hexdigest()}
        expected = completion_digest(fence=fence, attempt_id=attempt.session_id, run=run,
            intent_sha256=intent_sha256, result_sha256=result_sha256, report_disposition=disposition)
        if evidence_for is None:
            return path, expected
        from .ordinary_review_evidence import ProtectedOrdinaryResult
        require(type(evidence_for) is OrdinaryCompletionSignal
                and (evidence_for.project, evidence_for.fence, evidence_for.attempt_id,
                     evidence_for.claim_request_id, evidence_for.grant_sha256, evidence_for.scope_sha256,
                     evidence_for.run, evidence_for.completion_sha256) ==
                    (owner.project_name, fence, attempt.session_id,
                     grant.claim(self.remote.identity).request_id, grant.expected_grant_sha256,
                     grant.scope_sha256, run, expected)
                and original.project == owner.project_name
                and original.attempt_id == attempt.session_id
                and original.lease.fence.scope == grant.scope
                and original.lease.fence.source == grant.source
                and owner.running.get(issue.id) is attempt and attempt.settlement_record is record
                and self.current_no_write(original),
                'authority_ordinary_review_current_original')
        retained = observe_ordinary_completion_signal(path, evidence_for)
        require(retained is not None, 'authority_ordinary_review_notice_missing')
        return ProtectedOrdinaryResult(retained, original_id, intent_raw, result_raw, attempt.result_text,
                                       operation, disposition['kind'])

    def managed_codex_original_retained(self, issue_id, attempt_id):
        directory, original = self._managed_codex_original(issue_id, attempt_id)
        if directory is None:
            return False
        try:
            with _handoff_directory(directory) as fd:
                _retained_handoff_bytes(fd, original + '.codex-intent', 8192)
        except FileNotFoundError:
            return False
        return True

    def managed_codex_original_clear(self, issue_id, attempt_id):
        return (not self.managed_codex_original_retained(issue_id, attempt_id)
                and (self.managed_codex is None or self.managed_codex.original_clear(issue_id, attempt_id)))

    async def dispatch_managed_codex(self, *, issue, attempt, attempt_id, seconds, model, **turn):
        pair = self._running.get()
        require(self.managed_codex is not None and pair is not None
                and self._recipient_execution.get() is None, 'authority_managed_codex_context')
        grant, original = pair
        claim = self.current(issue.id)
        require(claim.lease.fence == original.lease.fence
                and claim.attempt_id == original.attempt_id == attempt_id
                and claim.project == original.project
                and claim.lease.fence.source == grant.source and claim.lease.fence.scope == grant.scope
                and self.attempt_account(grant, claim.attempt_id) == 'OffMenu',
                'authority_managed_codex_claim_changed')
        directory, original_id = self._managed_codex_original(issue.id, attempt_id)
        require(directory is not None, 'authority_managed_codex_workspace_unavailable')
        from .stock_codex import StockCodexBinding, StockCodexUnresolved
        run_native = turn.pop('run_native')
        prompt = turn.pop('prompt', None)
        workspace = turn.pop('workspace', None)
        project_active = turn.pop('project_active', None)
        prompt_sha256 = pinned_sha(turn.pop('prompt_sha256'))
        deadline = int(self.remote.clock().timestamp()) + seconds
        intent = {'schema': 'uif.native-codex-intent/1', 'fence': asdict(claim.lease.fence),
                  'attempt_id': attempt_id, 'original_id': original_id, 'model': model,
                  'auth_scope_sha256': digest(self.managed_codex.auth_scope_id),
                  'prompt_sha256': prompt_sha256, 'route': asdict(self.managed_codex.route),
                  'request_not_after': deadline}
        recorded = None
        persisted_outcome = None

        async def journaled_invocation(invoke, *, stock_thread_id=None):
            nonlocal recorded, persisted_outcome
            entry = intent
            if stock_thread_id is not None:
                route = self.managed_codex.route
                entry = dict(intent, route={'kind': 'stock-codex', 'model': route.model,
                                             'account_sha256': digest(route.user_id),
                                             'plan_type': route.plan_type, 'thread_id': stock_thread_id})
            retained = _retain_handoff_original(directory, original_id + '.codex-intent', wire(entry), 8192)
            require(retained.created, 'authority_managed_codex_original_requires_reconciliation')
            current = self.current(issue.id)
            require(current.lease.fence == claim.lease.fence and current.attempt_id == attempt_id
                    and self._managed_codex_original(issue.id, attempt_id) == (directory, original_id),
                    'authority_managed_codex_claim_changed')
            remaining = int((deadline - self.remote.clock().timestamp()) * 1000)
            require(remaining > 0, 'authority_managed_codex_original_deadline')
            result = await invoke(remaining, current)
            status, result_text = result.status, result.result_text
            require(type(status) is str and status in {'succeeded', 'failed', 'stalled', 'timed_out', 'cancelled', 'canceled'}
                    and type(result_text) is str,
                    'authority_managed_codex_outcome_unverified')
            # A local terminal status is useful recovery evidence. Only a
            # successful turn supplies a result. Never retain raw CLI errors.
            receipt = wire({'schema': 'uif.native-codex-result/1', 'intent_sha256': retained.producer_sha256,
                            'status': status, 'result_text': result_text if status == 'succeeded' else None})
            _retain_handoff_original(directory, original_id + '.codex-result', receipt, 256 * 1024)
            recorded = result
            persisted_outcome = (status, result_text)
            return result

        require(not self.managed_codex_original_retained(issue.id, attempt_id),
                'authority_managed_codex_original_requires_reconciliation')
        if type(self.managed_codex) is StockCodexBinding:
            require(type(prompt) is str and sha256(prompt.encode()).hexdigest() == prompt_sha256
                    and workspace == directory.parent.parent and callable(project_active),
                    'authority_stock_codex_turn_scope')

            async def stock_journal(*, invoke, stock_thread_id):
                heartbeat = None

                async def observe_lease(current):
                    # This timer is for custody renewal. Only Codex's event can
                    # settle the submitted read-only turn.
                    while True:
                        remaining = current.lease.expires_at - self.remote.clock().timestamp()
                        if remaining <= 0:
                            return
                        delay = remaining - 90 if remaining > 100 else min(10, remaining / 2)
                        await asyncio.sleep(delay)
                        try:
                            current = await asyncio.to_thread(self.current, issue.id)
                        except (OSError, Hold):
                            # Allow the existing authority read and same-fence
                            # renewal to recover without interrupting Codex.
                            continue

                async def observe(_, current):
                    nonlocal heartbeat
                    heartbeat = asyncio.create_task(observe_lease(current))
                    return await invoke()

                try:
                    result = await journaled_invocation(observe, stock_thread_id=stock_thread_id)
                finally:
                    if heartbeat is not None:
                        heartbeat.cancel()
                        await asyncio.gather(heartbeat, return_exceptions=True)
                # A terminal event remains durable evidence even if custody
                # changed. Only the current owner can send it for settlement.
                current = await asyncio.to_thread(self.current, issue.id)
                require(current.lease.fence == claim.lease.fence and current.attempt_id == attempt_id
                        and project_active(), 'authority_stock_codex_settlement_custody')
                # ``current`` is allowed to renew the existing fence while
                # the submitted turn waits for its authenticated terminal
                # event.  Carry that current lease into the following native
                # settlement lifecycle.  This is deliberately after the
                # retained result: custody loss still preserves the result
                # for reconciliation and never causes a replay.
                self._running.set((grant, current))
                return result

            async def retain_stock_observation(unresolved):
                """Persist bounded same-original uncertainty, never a terminal result."""
                require(type(unresolved) is StockCodexUnresolved,
                        'authority_stock_codex_observation_type')
                with _handoff_directory(directory) as fd:
                    intent_raw = _retained_handoff_bytes(fd, original_id + '.codex-intent', 8192)
                    try:
                        _retained_handoff_bytes(fd, original_id + '.codex-result', 256 * 1024)
                    except FileNotFoundError:
                        pass
                    else:
                        # A separately retained terminal remains the only
                        # terminal evidence; do not relabel it as uncertain.
                        return
                observation = wire({
                    'schema': 'uif.native-codex-observation/1',
                    'intent_sha256': sha256(intent_raw).hexdigest(),
                    'reason': unresolved.reason,
                })
                _retain_handoff_original(directory, original_id + '.codex-observation',
                                         observation, 8192)

            result = await self.managed_codex.dispatch(clock=self.remote.clock, seconds=seconds, model=model,
                claim=claim, journal=stock_journal, attempt=attempt, attempt_id=attempt_id,
                prompt=prompt, workspace=workspace, project_active=project_active,
                on_unresolved=retain_stock_observation,
                reservation=self._managed_codex_reservation.get(), issue=issue)
        else:
            async def legacy_journal(*, environment, maximum_runtime_ms):
                async def bounded(remaining, _):
                    return await run_native(environment=environment,
                                            maximum_runtime_ms=min(remaining, maximum_runtime_ms))

                return await journaled_invocation(bounded)

            result = await self.managed_codex.dispatch(clock=self.remote.clock, seconds=seconds, model=model,
                claim=claim, issue=issue, attempt=attempt, run_native=legacy_journal, **turn)
        require(recorded is not None and result is recorded, 'authority_managed_codex_result_not_retained')
        # The port returns the same mutable native attempt. Its identity says
        # nothing about changes made after the journal committed the result.
        status, result_text = getattr(result, 'status', None), getattr(result, 'result_text', None)
        require(type(status) is str and type(result_text) is str and (status, result_text) == persisted_outcome,
                'authority_managed_codex_result_changed_after_retention')
        return result

    def options(self):
        options = dict(authority_lifecycle=self, provider_discovery=self._installed_provider_discovery())
        if self.remote.ports is not None:
            options.update(self.remote.ports.launcher_options(), read_account_usage=self.usage,
                           open_fenced_connection=self.open_fenced)
        return options

    def _waiting_gate_body(self, claim, issue_id, original_id, body):
        """Reuse only the clock field of a byte-identical native gate comment."""
        prefix, _, human = body.partition('\n\n')
        match = re.fullmatch(r'<!-- stokowski:gate (.{1,4096}) -->', prefix)
        require(match is not None and bool(human), 'authority_waiting_gate_marker')
        marker = decode(match[1].encode(), limit=8192)
        if marker.get('status') != 'waiting':
            return body  # Other native effects keep exact-byte behavior.
        require(set(marker) == {'state', 'status', 'run', 'timestamp'}
                and type(marker['state']) is str and bool(marker['state'])
                and type(marker['run']) is int and marker['run'] > 0,
                'authority_waiting_gate_marker')
        return self._retain_tracking_clock(claim, issue_id, original_id, body, prefix, human, marker, '.gate-clock')

    def _investigation_tracking_body(self, claim, issue_id, original_id, body, fresh, grant):
        prefix, _, human = body.partition('\n\n')
        match = re.fullmatch(r'<!-- stokowski:state (.{1,4096}) -->', prefix)
        require(match is not None and bool(human), 'authority_successor_tracking_marker')
        marker = decode(match[1].encode(), limit=8192)
        run = marker.get('run')
        require(type(run) is int and run > 0 and marker.get('state') == 'investigate'
                and set(marker) in ({'state', 'run', 'timestamp'}, {'state', 'run', 'timestamp', 'workflow'}),
                'authority_successor_tracking_marker')
        identity = intake_identity('OffMenu', issue_id, grant.scope_sha256, run)
        require(fresh['attempt_id'] == grant.attempts[0] == f'cf-intake-{identity}-assess'
                and claim.attempt_id == f'cf-intake-{identity}-investigate'
                and claim.attempt_id in grant.attempts, 'authority_successor_tracking_attempt')
        return self._retain_tracking_clock(claim, issue_id, original_id, body, prefix, human, marker, '.state-clock')

    def _retain_tracking_clock(self, claim, issue_id, original_id, body, prefix, human, marker, suffix):
        stamp = marker['timestamp']
        pattern = r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{6})?\+00:00'
        require(type(stamp) is str and re.fullmatch(pattern, stamp) is not None,
                'authority_waiting_gate_clock')
        datetime.fromisoformat(stamp)
        field = f'"timestamp": "{stamp}"'
        require(prefix.count(field) == 1, 'authority_waiting_gate_marker')
        semantic = prefix.replace(field, '"timestamp": null', 1) + '\n\n' + human
        item = self.installation()['assignments'][issue_id]
        directory = Path(item['workspace_binding']['path']) / '.git/uif-original-effects'
        filename = original_id + suffix
        directory.mkdir(mode=0o700, exist_ok=True)
        require(directory == directory.resolve(strict=True), 'authority_private_receipt_directory')
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
                    'authority_private_receipt_directory')
            identity = {'fence': asdict(claim.lease.fence), 'original_id': original_id,
                        'semantic_sha256': sha256(semantic.encode()).hexdigest()}
            try:
                raw = _read_gate_clock(fd, filename)
            except FileNotFoundError:
                # Existing originals retain exact-byte semantics. Never infer
                # their original clock or migrate them to a new effect.
                try:
                    os.stat(original_id + '.linear', dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    return body
                try:
                    _publish_gate_clock(fd, filename, wire(dict(identity, timestamp=stamp)))
                except FileExistsError:
                    pass  # Reopen the winner; the semantic/fence checks below still apply.
                raw = _read_gate_clock(fd, filename)
                os.fsync(fd)
            linked = directory.lstat()
            require((linked.st_dev, linked.st_ino, linked.st_mode, linked.st_uid) ==
                    (info.st_dev, info.st_ino, info.st_mode, info.st_uid),
                    'authority_private_receipt_directory_changed')
        finally:
            os.close(fd)
        saved = decode(raw, limit=8192)
        prior = saved.get('timestamp')
        require(type(prior) is str and re.fullmatch(pattern, prior) is not None
                and saved == dict(identity, timestamp=prior)
                and raw == wire(saved), 'authority_waiting_gate_semantics_changed')
        datetime.fromisoformat(prior)
        return prefix.replace(field, f'"timestamp": "{prior}"', 1) + '\n\n' + human

    def _retain_investigation_tracking_intent(self, operation):
        """Only the writer of the first durable original may submit this marker."""
        item = self.installation()['assignments'][operation.fence.scope.key.issue_id]
        directory = Path(item['workspace_binding']['path']) / '.git/uif-original-effects'
        name = operation.original_id + '.linear'
        raw = wire(asdict(operation))
        with _handoff_directory(directory) as fd:
            try:
                _publish_private_original(fd, name, raw, prefix='.state-intent-')
                first = True
            except FileExistsError:
                first = False
            require(_retained_handoff_bytes(fd, name, 8192) == raw, 'authority_successor_tracking_intent_changed')
        return first

    def retained_linear(self, operation):
        """Keep the original fingerprint before a possibly partial network effect."""
        issue_id = operation.fence.scope.key.issue_id
        permit = self._recipient_execution.get()
        if permit is not None:
            permit.require_actor('comment', delegate_only=True)
            require(permit.report is not None and self._slot.get() == '_publish_run_report'
                    and operation == self._linear_operation(permit.claim.lease.fence, permit.claim.attempt_id,
                        '_publish_run_report', 'comment', {'body': permit.report.body}),
                    'authority_assessment_report_only_effect')
        item = self.installation()['assignments'][issue_id]
        directory = Path(item['workspace_binding']['path']) / '.git/uif-original-effects'
        destination = directory / (operation.original_id + '.linear')
        if not destination.exists():
            _preserve(directory, destination.name, wire(asdict(operation)))
        require(destination.resolve(strict=True) == destination and destination.stat().st_size <= 8192,
                'authority_linear_original_path')
        saved = decode(destination.read_bytes(), limit=8192)
        require(saved['fence'] == asdict(operation.fence) and saved['original_id'] == operation.original_id,
                'authority_linear_original_fence_changed')
        original = Operation(operation.fence, operation.original_id, saved['payload_sha256'])
        if original != operation:
            prior = self.remote.transport.request('/v1/linear/receipt', {'operation': asdict(original)},
                                                  allow_absent=True)
            if prior is not None:
                self._verified_terminal(original, prior)
                raise Hold('authority_previous_linear_effect_verified_different_original_payload')
            raise Hold('authority_previous_linear_send_unverified_different_original_payload')

    @staticmethod
    def _linear_original_id(fence, attempt_id, slot, kind):
        return digest({'attempt': attempt_id, 'slot': slot, 'kind': kind, 'issue': fence.scope.key.issue_id})

    def _linear_operation(self, fence, attempt_id, slot, kind, payload):
        original_id = self._linear_original_id(fence, attempt_id, slot, kind)
        args = {'attempt_id': attempt_id, 'issue_id': fence.scope.key.issue_id, **payload}
        return Operation(fence, original_id, digest({'kind': 'uif.linear-' + kind + '/1', **args}))

    def observe_stage_report(self, fence, attempt_id, body):
        """Read the exact original posted report; never send or settle a report.

        Caller supplies the original renderer's full body, not a model verdict
        or a report reconstructed from a prior stage. A verified effect proves
        only posting; stage acceptance and current eligibility are separate.
        """
        require(type(fence) is ClaimFence and type(attempt_id) is str and 0 < len(attempt_id) <= 256
                and type(body) is str and body != '', 'authority_stage_report_observation_input')
        operation = self._linear_operation(fence, attempt_id, '_publish_run_report', 'comment', {'body': body})
        result = self.remote.transport.request('/v1/linear/receipt',
                                               {'operation': asdict(operation)}, allow_absent=True)
        if result is None:
            return None
        require(type(result) is dict and result.keys() == {'id', 'receipt_sha256'},
                'authority_stage_report_observation_result')
        try:
            comment_id = str(UUID(result['id']))
        except (AttributeError, TypeError, ValueError):
            raise Hold('authority_stage_report_observation_result') from None
        require(comment_id == result['id'], 'authority_stage_report_observation_result')
        return comment_id, self._verified_terminal(operation, result)

    def linear(self, kind, issue_id, payload):
        slot = self._slot.get()
        require(slot is not None, 'authority_original_linear_slot_missing')
        body = payload.get('body')
        recipient = self._recipient_execution.get()
        fresh = self._fresh_assessment.get() if recipient is None else recipient
        successor = recipient is not None and recipient.stage == 'marked-investigation'
        successor_report = successor and slot == '_publish_run_report'
        successor_review = successor and slot == '_announce_review_state'
        if recipient is not None:
            recipient.require_actor('review-comment' if successor_review else
                    'report-comment' if successor_report else 'comment', delegate_only=True)
        if successor:
            if successor_review:
                require(kind == 'comment' and payload == {'body': body}, 'authority_successor_review_tracking_scope')
                recipient.verify_review_tracking(slot, issue_id, body)
            elif successor_report:
                require(kind == 'comment' and payload == {'body': body}, 'authority_successor_report_scope')
                recipient.verify_report(slot, issue_id, body)
            else:
                recipient.verify_tracking(slot, issue_id, body)
            fresh = None
        if fresh is not None:
            require(slot == '_publish_run_report' and kind == 'comment' and fresh.report is not None
                    and payload == {'body': fresh.report.body}
                    and issue_id == fresh.claim.lease.fence.scope.key.issue_id,
                    'authority_assessment_report_only_effect')
        claim = self.current(issue_id)
        if successor_report or successor_review:
            require(claim.attempt_id == recipient.claim.attempt_id
                    and claim.lease.fence == recipient.claim.lease.fence, 'authority_successor_report_fence')
        if fresh is not None:
            require(claim.attempt_id == fresh.claim.attempt_id and claim.lease.fence == fresh.claim.lease.fence,
                    'authority_assessment_report_fence')
        successor_tracking = False
        publish_tracking = slot == '_announce_publish_state'
        if publish_tracking:
            grant, selected = self._running.get()
            item = self.installation()['assignments'][issue_id]
            author = item.get('review_of', {}).get(claim.attempt_id)
            mark = item.get('fresh_assessment')
            require(kind == 'comment' and mark is not None
                    and author == mark['attempt_id'].removesuffix('-assess') + '-investigate'
                    and claim.attempt_id == author + '-auto-review' and claim.lease.fence == selected.lease.fence
                    and payload == {'body':body}, 'authority_source_free_publish_tracking')
            prefix, _, human = body.partition('\n\n')
            match = re.fullmatch(r'<!-- stokowski:state (.{1,4096}) -->', prefix)
            require(match is not None, 'authority_source_free_publish_tracking')
            marker = decode(match[1].encode(), limit=8192)
            self._native_state_marker(body, state='publish', run=marker.get('run'), workflow=marker.get('workflow'))
            original_id = self._linear_original_id(claim.lease.fence, claim.attempt_id, slot, kind)
            body = self._retain_tracking_clock(claim, issue_id, original_id, body, prefix, human, marker, '.publish-state-clock')
            payload = {'body':body}
            latest = self.current(issue_id)
            require(latest.attempt_id == claim.attempt_id and latest.lease.fence == claim.lease.fence,
                    'authority_source_free_publish_tracking_current')
        if (kind == 'comment' and slot == '_announce_state' and type(body) is str
                and body.startswith('<!-- stokowski:state {"state": "investigate",')):
            mark = self.installation()['assignments'][issue_id].get('fresh_assessment')
            if mark is not None:
                require(claim.attempt_id != mark['attempt_id'], 'authority_assessment_tracking_not_admitted')
                grant, _ = self._running.get()
                original_id = self._linear_original_id(claim.lease.fence, claim.attempt_id, slot, kind)
                body = self._investigation_tracking_body(claim, issue_id, original_id, body, mark, grant)
                payload = dict(payload, body=body)
                current = self.current(issue_id)
                require(current.lease.fence == claim.lease.fence and current.attempt_id == claim.attempt_id,
                        'authority_successor_tracking_claim_changed')
                successor_tracking = True
        if (kind == 'comment' and slot == '_enter_gate' and type(body) is str
                and body.startswith('<!-- stokowski:gate ')):
            original_id = self._linear_original_id(claim.lease.fence, claim.attempt_id, slot, kind)
            payload = dict(payload, body=self._waiting_gate_body(claim, issue_id, original_id, body))
            # A stale worker cannot carry clock retention into a new fence.
            current = self.current(issue_id)
            require(current.lease.fence == claim.lease.fence and current.attempt_id == claim.attempt_id,
                    'authority_waiting_gate_fence_changed')
        # Different semantic bytes for the same native stage and effect slot
        # remain a conflict. A clock-only retry recovers the exact first bytes.
        op = self._linear_operation(claim.lease.fence, claim.attempt_id, slot, kind, payload)
        if successor_tracking or successor_report or successor_review or publish_tracking:
            may_submit = self._retain_investigation_tracking_intent(op)
        else:
            self.retained_linear(op)
            may_submit = True
        result = self.remote.transport.request('/v1/linear/receipt', {'operation': asdict(op)}, allow_absent=True)
        if result is None:
            require(may_submit, 'authority_successor_report_outcome_unknown' if successor_report or successor_review or publish_tracking
                    else 'authority_successor_tracking_outcome_unknown')
            try:
                result = self.remote.transport.request('/v1/linear/' + kind,
                            {'operation': asdict(op), 'attempt_id': claim.attempt_id, **payload})
            except AuthorityUnavailable:
                if fresh is None and not (successor_report or successor_review or publish_tracking):
                    raise
                if successor_review or publish_tracking:
                    result = self.remote.transport.request('/v1/linear/receipt', {'operation': asdict(op)}, allow_absent=True)
                    require(result is not None, 'authority_successor_review_tracking_outcome_unknown')
                    self._verified_terminal(op, result)
                    return True
                require(self.observe_stage_report(claim.lease.fence, claim.attempt_id, body) is not None,
                        'authority_assessment_report_outcome_unknown')
                return True
        require(kind == 'comment' and str(UUID(result['id'])) == result['id'], 'authority_linear_comment_result')
        self._verified_terminal(op, result)
        return True

    def _verified_terminal(self, op, result):
        observed = self.remote.read_original(op)
        require(observed.state == 'terminal' and observed.terminal.status == 'verified'
                and observed.terminal.receipt_sha256 == result['receipt_sha256'],
                'authority_linear_effect_unsettled')
        return observed.terminal

    def upload(self, filename, content_type, data):
        require(self._recipient_execution.get() is None, 'authority_recovery_artifact_upload_held')
        pair = self._running.get()
        require(pair is not None and self._slot.get() == '_publish_run_report'
                and type(data) is bytes and 0 < len(data) <= 8 * 1024 * 1024,
                'authority_stage_artifact_scope')
        issue_id = pair[0].scope.key.issue_id
        claim = self.current(issue_id)
        body_sha = sha256(data).hexdigest()
        args = {'attempt_id': claim.attempt_id, 'filename': filename, 'content_type': content_type}
        op = Operation(claim.lease.fence, digest({'attempt': claim.attempt_id,
                       'slot': 'retained-artifact', 'issue': issue_id, 'filename': filename}),
                       digest({'kind': 'uif.linear-upload/1', 'issue_id': issue_id, **args,
                               'size': len(data), 'body_sha256': body_sha}))
        self.retained_linear(op)
        result = self.remote.transport.request('/v1/linear/receipt', {'operation': asdict(op)}, allow_absent=True)
        if result is None:
            result = self.remote.transport.request('/v1/linear/upload', {**args, 'operation': asdict(op),
                                              'body_base64': b64encode(data).decode('ascii')}, timeout=60)
        asset = urlsplit(result['asset_url'])
        require(asset.scheme == 'https' and asset.netloc == 'uploads.linear.app'
                and asset.path.startswith('/') and not asset.fragment and not asset.query,
                'authority_artifact_destination')
        self._verified_terminal(op, result)
        return result['asset_url']


class _LinearClient:
    def __init__(self, reader, composition):
        self._reader, self._composition = reader, composition

    def __getattr__(self, name):
        if name in _LINEAR_READS:
            return getattr(self._reader, name)
        raise AttributeError(name)

    async def _graphql(self, query, variables):
        require(type(query) is str and query.isascii()
                and sha256(query.encode()).hexdigest() == _PUBLICATION_COMMENTS_QUERY_SHA256,
                'authority_linear_publication_comments_query')
        require(type(variables) is dict and variables.keys() == {'issueId', 'after'},
                'authority_linear_publication_comments_variables')
        issue_id, after = variables['issueId'], variables['after']
        require(type(issue_id) is str and bool(issue_id)
                and (after is None or type(after) is str and bool(after)),
                'authority_linear_publication_comments_variables')
        return await self._reader._graphql(query, {'issueId': issue_id, 'after': after})

    async def post_comment(self, issue_id, body):
        native = self._composition
        permit = native._recipient_execution.get()
        if permit is None:
            return await asyncio.to_thread(native.linear, 'comment', issue_id, {'body': body})
        permit.require_actor(owner_only=True)
        family = 'comment'
        if permit.stage == 'marked-investigation':
            if native._slot.get() == '_announce_review_state':
                permit.verify_review_tracking(native._slot.get(), issue_id, body)
                family = 'review-comment'
            elif native._slot.get() == '_publish_run_report':
                permit.verify_report(native._slot.get(), issue_id, body)
                family = 'report-comment'
            else:
                permit.verify_tracking(native._slot.get(), issue_id, body)
        else:
            require(native._slot.get() == '_publish_run_report' and permit.report is not None
                    and permit.report.body == body and issue_id == permit.claim.lease.fence.scope.key.issue_id,
                    'authority_assessment_report_only_effect')
        cancelled = Event()
        selected = None

        def require_thread():
            require(not cancelled.is_set() and current_thread() is selected, 'authority_recovery_comment_thread')

        bound = permit.prepare_thread(family, lambda: native.linear('comment', issue_id, {'body': body}),
                                      require_thread)

        def submit():
            nonlocal selected
            selected = current_thread()
            try:
                return bound()
            finally:
                selected = None

        task = asyncio.create_task(asyncio.to_thread(submit))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled.set()
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not task.cancelled():
                task.exception()
            raise

    async def update_issue_state(self, issue_id, state_name):
        # The installed Linear issueUpdate has no atomic match-on-current-state predicate.
        return False

    async def add_label(self, issue_id, label_id):
        raise Hold('authority_linear_label_receiver_unavailable')

    async def create_label(self, team_id, name, color=None):
        raise Hold('authority_linear_label_receiver_unavailable')

    async def upload_file(self, filename, content_type, data):
        require(self._composition._recipient_execution.get() is None, 'authority_recovery_artifact_upload_held')
        return await asyncio.to_thread(self._composition.upload, filename, content_type, data)


_REMOTE_AUTHORITY_SCHEMA = 'uif.stokowski-remote-authority/1'
_LOCAL_AUTHORITY_SCHEMA = 'uif.stokowski-local-authority/1'
_ROUTED_AUTHORITY_SCHEMAS = (_REMOTE_AUTHORITY_SCHEMA, _LOCAL_AUTHORITY_SCHEMA)


def _authority_transport(record):
    if record.get('schema') == _REMOTE_AUTHORITY_SCHEMA:
        return AccessTransport(record['origin'], record['access_credential'])
    require(record.get('schema') == _LOCAL_AUTHORITY_SCHEMA
            and 'origin' not in record and 'access_credential' not in record,
            'authority_local_installation')
    socket = record.get('local_socket')
    require(type(socket) is dict and socket.keys() == {'path', 'peer_uid', 'directory_uid'}
            and type(socket['path']) is str, 'authority_local_installation')
    return UnixAuthorityTransport(socket['path'], peer_uid=socket['peer_uid'],
                                  directory_uid=socket['directory_uid'])


def _authority_transport_matches(record, transport):
    if record.get('schema') == _REMOTE_AUTHORITY_SCHEMA:
        return (not isinstance(transport, UnixAuthorityTransport)
                and 'local_socket' not in record
                and record['origin'].rstrip('/') == 'https://' + transport.host
                and Path(record['access_credential']) == transport._credential_file)
    expected = _authority_transport(record)
    return (type(transport) is UnixAuthorityTransport
            and (transport._unix_path, transport._unix_uid, transport._unix_dir_uid)
            == (expected._unix_path, expected._unix_uid, expected._unix_dir_uid))


def _mounted_startup_binding(config, identity, unit, stage):
    require((unit, stage) == (config['unit'], config['stage']), 'authority_start_target')
    return (unit, stage, identity.authority_id, identity.session_id, config['coordinator_epoch'],
            identity.deployment_sha256, identity.policy_sha256)


def _mounted_startup_receipt(config, identity, transport, clock, unit, stage):
    expected = _mounted_startup_binding(config, identity, unit, stage)
    challenge = token_hex(24)
    start = time.monotonic()
    receipt = transport.request('/v1/startup/read', {'unit': unit, 'stage': stage,
                                'nonce': challenge}, timeout=4)
    fields = ('unit', 'stage', 'authority_id', 'session_id', 'coordinator_epoch',
              'deployment_sha256', 'policy_sha256')
    now = clock().timestamp()
    require(tuple(receipt.get(k) for k in fields) == expected and receipt.get('nonce') == challenge
            and type(receipt.get('expires_at')) is int and now < receipt['expires_at'] <= now + 5
            and time.monotonic() - start < 5, 'authority_start_receipt')
    return expected, receipt['expires_at']


def _mounted_startup_arguments(config, identity, clock, observe):
    unit, stage = config['unit'], config['stage']
    binding = _mounted_startup_binding(config, identity, unit, stage)

    def verifier(request):
        schema, wanted, deadline = request
        require(schema == 'uif.stokowski.native-start/1' and wanted == binding
                and time.monotonic_ns() < deadline, 'authority_start_challenge')
        verified, expires = observe(unit, stage)
        remaining = expires - clock().timestamp()
        valid_until = min(deadline, time.monotonic_ns() + int(remaining * 1_000_000_000))
        require(time.monotonic_ns() < valid_until and verified == wanted, 'authority_start_expired')
        return request, verified, 'mounted', valid_until

    return dict(startup_binding=binding, startup_verifier=verifier)


def load_guarded_startup(path, unit, stage, *, managed_codex=None, managed_codex_factory=None,
                         expected_local_socket=None, allow_local_dynamic_routing=False):
    """Select routed, commissioned no-route or explicitly stopped startup."""
    data = protected_record(path)
    require(type(allow_local_dynamic_routing) is bool
            and (not allow_local_dynamic_routing or expected_local_socket is not None),
            'authority_local_dynamic_start_pin')
    if expected_local_socket is not None:
        socket = data.get('local_socket')
        require(data.get('schema') == _LOCAL_AUTHORITY_SCHEMA
                and (data.get('unit'), data.get('stage')) == (unit, stage)
                and type(data.get('coordinator_epoch')) is int and data['coordinator_epoch'] > 0
                and 'origin' not in data and 'access_credential' not in data
                and type(expected_local_socket) is tuple and len(expected_local_socket) == 3
                and type(socket) is dict and socket.keys() == {'path', 'peer_uid', 'directory_uid'}
                and type(socket['path']) is str and type(socket['peer_uid']) is int
                and type(socket['directory_uid']) is int
                and (socket['path'], socket['peer_uid'], socket['directory_uid']) == expected_local_socket,
                'authority_local_start_pin')
    local_readback = {} if expected_local_socket is None else {'_expected_record': data}
    if managed_codex_factory is not None:
        from .managed_codex import ManagedCodexBinding
        from .stock_codex import StockCodexBinding
        require(managed_codex is None and data.get('schema') in _ROUTED_AUTHORITY_SCHEMAS
                and (data.get('unit'), data.get('stage')) == (unit, stage)
                and callable(managed_codex_factory), 'authority_managed_codex_installation')
        managed_codex = managed_codex_factory(path, unit, stage)
        require(type(managed_codex) in (ManagedCodexBinding, StockCodexBinding) and protected_record(path) == data,
                'authority_managed_codex_installation')
    if data.get('schema') in _ROUTED_AUTHORITY_SCHEMAS and 'route' in data and data['route'] is None:
        require((data.get('unit'), data.get('stage')) == (unit, stage)
                and type(data.get('coordinator_epoch')) is int and data['coordinator_epoch'] > 0
                and data.get('reviewer_route') is None and 'hold_reason' not in data,
                'authority_no_route_installation')
        if managed_codex is not None or allow_local_dynamic_routing:
            dynamic = ({'allow_local_dynamic_routing': True} if allow_local_dynamic_routing else {})
            composition = load_composition(path, managed_codex=managed_codex, **local_readback, **dynamic)
            return composition, composition.startup_arguments()
        identity = AuthorityIdentity(**data['native_identity'])
        transport = _authority_transport(data)

        def clock():
            return datetime.now(UTC)

        def observe(unit, stage):
            require(protected_record(path) == data, 'authority_installation_changed')
            receipt = _mounted_startup_receipt(data, identity, transport, clock, unit, stage)
            require(protected_record(path) == data, 'authority_installation_changed')
            return receipt

        arguments = _mounted_startup_arguments(data, identity, clock, observe)
        return None, dict(arguments, commissioned_no_route=True)
    if data.get('schema') != 'uif.stokowski-remote-idle/1':
        composition = load_composition(path, managed_codex=managed_codex, **local_readback)
        return composition, composition.startup_arguments()

    require(data.keys() == {'schema', 'unit', 'stage', 'origin', 'access_credential',
                            'native_identity', 'coordinator_epoch', 'hold_reason'}
            and (data['unit'], data['stage']) == (unit, stage)
            and type(data['coordinator_epoch']) is int and data['coordinator_epoch'] > 0
            and data['hold_reason'] in ('free_route_unavailable', 'free_quota_unavailable'),
            'authority_idle_installation')
    identity = AuthorityIdentity(**data['native_identity'])
    transport = AccessTransport(data['origin'], data['access_credential'])
    binding = (unit, stage, identity.authority_id, identity.session_id, data['coordinator_epoch'],
               identity.deployment_sha256, identity.policy_sha256)

    def verifier(request):
        schema, wanted, deadline = request
        require(schema == 'uif.stokowski.native-start/1' and wanted == binding
                and time.monotonic_ns() < deadline
                and protected_record(path) == data, 'authority_idle_challenge')
        status = transport.request('/v1/status', timeout=4)
        require(all(status.get(k) == v for k, v in asdict(identity).items())
                and status.get('role') == 'native' and status.get('stopped') is True
                and type(status.get('coordinator_epoch')) is int
                and status['coordinator_epoch'] == data['coordinator_epoch']
                and protected_record(path) == data and time.monotonic_ns() < deadline,
                'authority_idle_status_binding')
        return request, binding, 'stopped_idle', deadline

    return None, dict(startup_binding=binding, startup_verifier=verifier,
                      idle_reason=data['hold_reason'])


def load_composition(path, *, managed_codex=None, _expected_record=None, allow_local_dynamic_routing=False):
    data = protected_record(path)
    require(type(allow_local_dynamic_routing) is bool
            and (not allow_local_dynamic_routing or _expected_record is not None
                 and data == _expected_record and data.get('schema') == _LOCAL_AUTHORITY_SCHEMA),
            'authority_local_dynamic_start_pin')
    if _expected_record is not None:
        require(data == _expected_record and data.get('schema') == _LOCAL_AUTHORITY_SCHEMA,
                'authority_local_start_pin')
    identity = AuthorityIdentity(**data['native_identity'])
    route = data['route']
    require(route is not None or managed_codex is not None or allow_local_dynamic_routing,
            'authority_no_native_sender')
    issuer_data = data['quota_issuer'] if route is not None else data.get('quota_issuer')
    issuer = AuthorityIdentity(**issuer_data) if issuer_data is not None else None
    remote = RemoteAuthority(_authority_transport(data),
                             native=identity, quota_issuer=issuer,
                             route=FreeRoute(**route) if route is not None else None,
                             repository_id=data['repository_id'], workspace_id=data['workspace_id'],
                             project_id=data['project_id'],
                             reviewer_route=FreeRoute(**data['reviewer_route']) if data.get('reviewer_route') else None,
                             atomic_claim_renewal=data.get('atomic_claim_renewal', False))
    value = NativeComposition(remote, path, managed_codex=managed_codex)
    value.installation()
    return value

# Each slot is a native semantic operation. The receiving authority keeps a
# single original across retries even if a fresh Linear marker has a new time.
_COMMENT_SLOTS = (
    '_enter_gate', '_transition', '_announce_state', '_hold_prelaunch_input',
    '_settle_contribution_receiving', '_settle_checkpoint_receiving', '_refresh_management_holds',
    '_publication_preflight', '_publish_run_report',
)


@dataclass(frozen=True)
class OrdinaryCompletionSignal:
    """Evidence locator for the independent owner; never an accepted verdict."""

    project: str
    fence: ClaimFence
    attempt_id: str
    claim_request_id: str
    grant_sha256: str
    scope_sha256: str
    run: int
    completion_sha256: str


_ORDINARY_COMPLETION_SIGNAL_LIMIT = 8192


def _ordinary_completion_signal_member(signal):
    require(type(signal) is OrdinaryCompletionSignal, 'authority_ordinary_completion_signal_identity')
    return pinned_sha(signal.claim_request_id) + '.ordinary-completion-signal'


def observe_ordinary_completion_signal(path, expected):
    """Read the native owner's retained notice for a verified exact workspace.

    The caller resolves the workspace and expected current original within
    the existing native custody. Neither is request-provided authority.
    A notice proves reservation of notification, not delivery or review.
    """
    name = _ordinary_completion_signal_member(expected)
    with _handoff_directory(path / '.git/uif-original-effects') as fd:
        try:
            raw = _retained_handoff_bytes(fd, name, _ORDINARY_COMPLETION_SIGNAL_LIMIT)
        except FileNotFoundError:
            return None
    require(raw == wire(asdict(expected)), 'authority_ordinary_completion_signal_original_changed')
    return expected


def _signal_ordinary_completion(path, signal, port):
    # A transport failure and a crash after reservation are observe-only.
    # The recipient independently loads and reviews the protected original.
    kept = _retain_handoff_original(path / '.git/uif-original-effects',
        _ordinary_completion_signal_member(signal), wire(asdict(signal)), _ORDINARY_COMPLETION_SIGNAL_LIMIT)
    if kept.created:
        port(signal)


def install_sinks(orchestration, composition, *, ordinary_completion_signal=None):
    """Install on pinned native classes before startup.

    Optional signal is injected only by protected deployment wiring. It must
    use a bounded independently authenticated owner transport. Its result is
    ignored; it must not perform acceptance under the native identity.
    """
    require(ordinary_completion_signal is None or callable(ordinary_completion_signal),
            'authority_ordinary_completion_signal_port')
    advancing_review = ContextVar('verified_local_review_continuation', default=None)
    from .review_checkpoint import install_checkpoint_reuse
    if hasattr(orchestration.publication_mod, 'source_free_checkpoint'):
        install_checkpoint_reuse(orchestration.publication_mod, composition)
    original_client = orchestration.LinearClient
    require(not getattr(original_client, '_shared_receiver', False), 'authority_composition_already_installed')
    owner = orchestration.Orchestrator
    retained_entry = getattr(owner, '_retains_recipient_entry', None)
    if callable(retained_entry):
        def retain_normal_delivery(native_owner, workspace_root, issue_identifier):
            expected = Path(workspace_root) / issue_identifier
            with composition._normal_delivery_lock:
                retained = tuple(composition._normal_deliveries.values())
            if any(proof.workspace == expected for proof, _, _ in retained):
                return True  # Retention is not execution or publication permission.
            return retained_entry(native_owner, workspace_root, issue_identifier)
        owner._retains_recipient_entry = retain_normal_delivery
    from .source_free_terminal import SourceFreeTerminalRecovery
    terminal_recovery = SourceFreeTerminalRecovery(orchestration, composition)
    composition._source_free_terminal = terminal_recovery
    original_reconcile = owner._reconcile
    original_settle = owner._resume_settlement
    original_preflight = owner._publication_preflight
    original_bootstrap = getattr(owner, '_prepare_project_environment', None)
    slots = {name: getattr(owner, name) for name in _COMMENT_SLOTS}
    require(all(asyncio.iscoroutinefunction(fn) for fn in slots.values()), 'authority_unrecognized_native_sink')
    native_report = slots['_publish_run_report']
    source_sha = None
    if not hasattr(native_report, '__wrapped__'):
        try:
            hook = signature(native_report, follow_wrapped=False).parameters.get('verified_assessment_report')
            if hook is not None and hook.kind is Parameter.KEYWORD_ONLY and hook.default is None:
                source_sha = sha256(getsource(native_report).encode()).hexdigest()
        except (OSError, TypeError, ValueError):
            pass
    composition._verified_assessment_report_sink = (
        native_report if source_sha == _VERIFIED_ASSESSMENT_REPORT_SINK_SHA256 else None)

    successor_methods = {
        '_resume_settlement': '24f961490789667df1544acc7fa075539cad5e3614cdff3f2a3df3bfb4458dd3',
        '_transition': 'f4751bef0f570130aa6c6669b4ea4fdb7f7713827c9ef908be43503dbf4a3d6b',
        '_announce_state': 'b7e170ac754ddce03bad4c1c7e0a7f7d29e313d6f3b2e0ae157ac4b395fd5a15',
        '_save_settlement': '5d971ceb3f2aa0877f8fffbc036998afd90b3afdcbd0e6b63f7f095cba2dad7d',
        '_schedule_retry': 'd4fb9d11370f173aaf31fcd71b8ef32042c21cbe4452a255721ce8da9c1a99a3',
    }
    try:
        saver = orchestration.publication_mod.save
        composition._successor_settlement_qualified = (not hasattr(saver, '__wrapped__') and
            sha256(getsource(saver).encode()).hexdigest() ==
            '1cd969eea145cff2b828e1d7be9916b84b3a13531e7ee12ad2d6cf2c8a814ec9' and all(
            not hasattr(getattr(owner, name), '__wrapped__') and
            sha256(getsource(getattr(owner, name)).encode()).hexdigest() == pin
            for name, pin in successor_methods.items()))
    except (AttributeError, OSError, TypeError):
        composition._successor_settlement_qualified = False

    def client(*args, **kwargs):
        return _LinearClient(original_client(*args, **kwargs), composition)
    client._shared_receiver = True

    def wrap(name, native):
        @wraps(native)
        async def with_original(*args, **kwargs):
            slot = composition._slot.set(name)
            try:
                review = advancing_review.get()
                if review is not None:
                    verify, selected_owner, selected_issue, selected_run, selected_record = review
                    verify()
                    if name == '_announce_state':
                        require(args == (selected_owner, selected_issue, 'independent-review', selected_run)
                                and not kwargs, 'authority_review_continuation_scope')
                        return None  # Exact tracking original was independently verified before native attempted.
                    require(name == '_transition' and args == (selected_owner, selected_issue, 'complete')
                            and kwargs.get('settlement') is selected_record
                            and set(kwargs) == {'assessed_input', 'settlement'}, 'authority_review_continuation_scope')
                    # This bounded agent transition cannot retire a terminal issue or release custody.
                    # Current active scope was read before native marked its local transition attempted.
                    return await native(*args, assessed_input=kwargs['assessed_input'], settlement=None)
                advancing = composition._advancing_assessment.get()
                if advancing is not None and advancing[0]:
                    _, verify, expected_owner, expected_issue, expected_run = advancing
                    verify()
                    if name == '_announce_state':
                        require(args == (expected_owner, expected_issue, 'investigate', expected_run)
                                and not kwargs, 'assessment_successor_transition_scope')
                        return None  # The actual successor task submits this original tracking slot.
                    require(name == '_transition', 'assessment_successor_transition_scope')
                recipient = composition._recipient_execution.get()
                if recipient is not None and recipient.stage == 'marked-investigation':
                    recipient.require_actor(owner_only=True)
                    if name == '_publish_run_report':
                        native_owner, issue, attempt, workspace, state = args
                        require(not kwargs and state == attempt.state_name == 'investigate'
                                and native_owner.project_name == 'OffMenu'
                                and recipient.report is not None and recipient.report.run == recipient.run
                                and attempt.status == 'succeeded' and attempt.session_id == recipient.claim.attempt_id
                                and Path(workspace) == recipient.workspace
                                and attempt.result_text == _native_report(recipient.report.raw.decode()),
                                'authority_successor_report_original')
                        await _LinearClient(None, composition).post_comment(issue.id, recipient.report.body)
                        report = parse_assessment_report(recipient.report.raw)
                        if report.get('verdict') == 'approve':
                            attempt.report = report
                            attempt.report_posted = True
                        return None
                    require(name == '_announce_state' and args[2:] == ('investigate', recipient.run) and not kwargs,
                            'authority_successor_downstream_held')
                    return await native(*args, **kwargs)
                if recipient is not None:
                    recipient.require_actor(owner_only=True)
                    if name == '_announce_state':
                        native_owner, issue, state, run = args
                        require(state == 'assess' and native_owner.project_name == 'OffMenu'
                                and recipient.claim.lease.fence.scope.key.issue_id == issue.id
                                and native_owner._issue_state_runs.get(issue.id, 1) == run,
                                'authority_recovery_selected_stage')
                        return None
                    require(name == '_publish_run_report'
                            and native is composition._verified_assessment_report_sink,
                            'authority_recovery_later_stage_held')
                    native_owner, issue, attempt, workspace, state = args
                    if attempt.status != 'succeeded':
                        return None
                    verified = composition._verified_assessment_report(recipient, issue, attempt, workspace, state)
                    return await native(native_owner, issue, attempt, workspace, state,
                                        verified_assessment_report=verified)
                execution = composition._fresh_assessment.get()
                if execution is not None:
                    if name == '_publish_run_report':
                        return await publish_fresh(native, execution, *args, **kwargs)
                    if name == '_announce_state':
                        return await announce_fresh(native, execution, *args, **kwargs)
                if name == '_announce_state' and len(args) == 4 and not kwargs:
                    native_owner, issue, state, run = args
                    if state == 'assess' and composition._admin_assessment.get() == issue.id:
                        return None  # An admin assessment has no Linear tracking side effect.
                    if await composition.announce_protected_ordinary_start(native_owner, issue, state, run):
                        return None
                if name == '_publish_run_report' and len(args) == 5 and not kwargs:
                    owner, issue, attempt, workspace, state = args
                    if state == 'assess' and composition._admin_assessment.get() == issue.id:
                        admin_pair = composition.bound_assess_only(owner, issue, attempt)
                        require(admin_pair is not None, 'authority_assess_only_claim_changed')
                        if attempt.status == 'succeeded':
                            grant, original = admin_pair
                            record = attempt.settlement_record
                            require(record.get('assessment_result_sha256') is not None
                                    and type(record.get('provider_receipt')) is dict
                                    and record['provider_receipt'].get('role') == 'assess'
                                    and record['provider_receipt'].get('session_id') == attempt.session_id,
                                    'authority_assess_only_provider_result')
                            record['assess_only'] = True
                            # Provider session is already captured in its receipt.
                            attempt.session_id = original.attempt_id
                            record['session_id'] = attempt.session_id
                            owner._save_settlement(issue, record)
                        return None  # The dedicated local disposition owns the report.
                    context = composition.ordinary_read_only_context(owner, issue, attempt)
                    if context is not None and state == attempt.state_name and attempt.status == 'succeeded':
                        grant, original = context
                        no_write = await asyncio.to_thread(composition.current_no_write, original)
                        if no_write:
                            record = attempt.settlement_record
                            require(owner.running.get(issue.id) is attempt
                                    and record.get('phase') == 'report-unknown'
                                    and 'expected_report_body' not in record
                                    and Path(workspace) == composition.verify_workspace(owner, issue, grant),
                                    'authority_read_only_report_owner')
                            record['no_write_report_suppressed'] = True
                            owner._save_settlement(issue, record)
                            return None
                if name == '_announce_state' and len(args) == 4 and args[2] == 'publish':
                    native_owner, issue, _, run = args
                    pair = composition._running.get()
                    item = composition.installation()['assignments'].get(issue.id, {})
                    mark = item.get('fresh_assessment')
                    current_attempt = pair[1].attempt_id if pair is not None else None
                    author = item.get('review_of', {}).get(current_attempt)
                    if (mark is not None and author == mark['attempt_id'].removesuffix('-assess') + '-investigate'
                            and current_attempt == author + '-auto-review'):
                        current = native_owner.running.get(issue.id)
                        record = getattr(current, 'settlement_record', {})
                        require(not kwargs and current is not None and current.state_name == 'independent-review'
                                and current.session_id == current_attempt and record.get('event') == 'full-accept'
                                and record.get('target') == 'publish' and record.get('run') == run
                                and record.get('report_posted') is True
                                and native_owner._issue_current_state.get(issue.id) == 'publish',
                                'authority_source_free_publish_tracking')
                        composition._slot.set('_announce_publish_state')
                return await native(*args, **kwargs)
            finally:
                composition._slot.reset(slot)
        return with_original

    async def announce_fresh(native, execution, native_owner, issue, state, run):
        if (native_owner.project_name == 'OffMenu' and state == 'assess'
                and execution.claim.lease.fence.scope.key.issue_id == issue.id
                and asyncio.current_task() is execution.permit.winner):
            # The registered worker already logs its native dispatch locally.
            # This advisory announcement is not the authorized report effect.
            return None
        return await native(native_owner, issue, state, run)

    async def publish_fresh(native, execution, native_owner, issue, attempt, workspace_path, state_name):
        require(native_owner.project_name == 'OffMenu'
                and asyncio.current_task() is execution.permit.winner,
                'authority_assessment_report_owner')
        require(composition._verified_assessment_report_sink is native, 'authority_assessment_native_report_sink')
        if attempt.status != 'succeeded':
            return None
        verified = composition.verified_fresh_assessment_report(issue, attempt, workspace_path, state_name)
        return await native(native_owner, issue, attempt, workspace_path, state_name,
                            verified_assessment_report=verified)

    @wraps(original_settle)
    async def settle(native_owner, issue, attempt):
        try:
            try:
                return await settle_bound(native_owner, issue, attempt)
            except _HistoricalSettlementRequired:
                return await composition.settle_historical_read_only(native_owner, issue, attempt, orchestration.logger)
        except (Hold, OSError, KeyError, ValueError) as error:
            attempt.error = 'Original shared settlement awaiting reconciliation: ' + type(error).__name__
            orchestration.logger.warning('Original shared settlement held for %s (%s)', issue.identifier, type(error).__name__)
            return False

    async def settle_approved_successor(native_owner, issue, attempt, record):
        from .fresh_assessment_terminal import advance_marked_assessment, unattempted_native_settlement
        scope, run = record['scope_sha256'], record['run']
        selected_task = asyncio.current_task()
        original_record = wire(record)

        def verify():
            active = native_owner._tasks.get(issue.id)
            require(asyncio.current_task() is selected_task and native_owner.running.get(issue.id) is attempt
                    and (active is None or active is selected_task or active.done())
                    and not selected_task.cancelling() and attempt.settlement_record is record
                    and native_owner._issue_current_state.get(issue.id) in ('assess', 'investigate')
                    and issue.id not in native_owner.completed and issue.id not in native_owner._pending_gates
                    and issue.id not in getattr(native_owner, '_terminal_observed', {})
                    and native_owner._issue_state_runs.get(issue.id, 1) == run
                    and native_owner.pool is not None and not native_owner.pool.is_paused(native_owner.project_name)
                    and composition._successor_stage_qualification(native_owner, issue, run) is True,
                    'assessment_successor_settlement_owner')

        grant = composition.assignment(native_owner.project_name, issue.id, scope)
        require(grant is not None, 'assessment_successor_grant')
        path = composition.verify_workspace(native_owner, issue, grant)
        frozen = path / '.stokowski/settlement.json'
        require(frozen.resolve(strict=True) == frozen and frozen.is_file() and frozen.stat().st_size <= 1024 * 1024
                and wire(decode(frozen.read_bytes(), limit=1024 * 1024)) == original_record,
                'assessment_successor_saved_disposition')
        advance = advance_marked_assessment(composition, native_owner, issue, attempt, verify)
        current = composition.remote.read_claim('OffMenu', advance['attempt_id'], True)
        require(current is not None and asdict(current.lease.fence) == advance['current']['fence']
                and not composition.remote.transport.observe_successor_entry(
                    {'current': asdict(current.lease), 'advance': advance}),
                'assessment_successor_entry_already_attempted')
        verify()
        directory = path / '.git/uif-original-effects'
        lease = current.lease
        def verify_transition():
            verify()
            observed = composition.remote.read_claim('OffMenu', current.attempt_id, True)
            require(observed is not None and observed.lease.fence == lease.fence
                    and composition.remote.clock().timestamp() < observed.lease.expires_at,
                    'assessment_successor_not_current')

        def verify_unentered():
            verify_transition()
            current_claim = composition.remote.read_claim('OffMenu', current.attempt_id, True)
            require(current_claim is not None and current_claim.lease.fence == lease.fence
                    and not composition.remote.transport.observe_successor_entry(
                        {'current':asdict(current_claim.lease), 'advance':advance}),
                    'assessment_successor_entry_already_attempted')

        with unattempted_native_settlement(path, advance, record, verify_unentered):
            scope_binding = [True, verify_transition, native_owner, issue, run]
            tag = composition._advancing_assessment.set(scope_binding)
            # The first assessment and the timer for its successor have different
            # capabilities. The real successor task must acquire its own entry.
            contexts = (composition._fresh_assessment, composition._running, composition.remote.transport._dispatch_permit)
            tokens = [c.set(None) for c in contexts]
            try:
                verify_transition()
                result = await original_settle(native_owner, issue, attempt)
            finally:
                scope_binding[0] = False
                for context, token in zip(contexts, tokens):
                    context.reset(token)
                composition._advancing_assessment.reset(tag)
            if result is True and record.get('phase') == 'complete' and not record.get('terminal_retired'):
                _retain_handoff_original(directory, advance['request_id'] + '.successor-workspace',
                    wire({'advance': advance, 'workspace_sha256': workspace_recovery_digest(path)}), 8192)
            return result

    async def settle_marked_review(native_owner, issue, attempt, mark):
        """Verify both external originals before the pinned local-only transition."""
        record = attempt.settlement_record
        run = native_owner._issue_state_runs.get(issue.id, 1)
        scope = record['scope_sha256']
        author = mark['attempt_id'].removesuffix('-assess') + '-investigate'
        reviewer = author + '-auto-review'
        item = composition.installation()['assignments'][issue.id]
        item_sha = digest(item)
        grant = composition.assignment('OffMenu', issue.id, scope)
        require(composition._successor_settlement_qualified and composition._successor_native_worker_qualified
                and grant is not None and author == attempt.session_id and reviewer in grant.attempts
                and item.get('review_of', {}).get(reviewer) == author
                and composition.attempt_account(grant, reviewer) == 'UIF', 'authority_review_continuation_reviewer')
        states = native_owner._states_for(issue)
        target = states.get('independent-review')
        require(states['investigate'].transitions.get('complete') == 'independent-review'
                and target is not None and target.type == 'agent'
                and target.permission_mode == 'plan' and target.runner == 'cloudflare'
                and (target.publication is None or type(target.publication) is dict
                    and (not target.publication or target.publication.get('role') == 'review'))
                and record.get('issue_id') == issue.id and record.get('session_id') == author
                and record.get('run') == run and record.get('state') == 'investigate'
                and record.get('event') == 'complete' and record.get('target') == 'independent-review',
                'authority_review_continuation_native_route')
        current = composition.remote.read_claim('OffMenu', author, True)
        require(current is not None and current.attempt_id == author
                and current.lease.fence.source == grant.source and current.lease.fence.scope == grant.scope
                and current.lease.fence.coordinator_epoch == grant.expected_coordinator_epoch
                and composition.remote.clock().timestamp() < current.lease.expires_at,
                'authority_review_continuation_current')
        path = native_owner._settlement_path(issue)
        selected_task = asyncio.current_task()
        def verify_selected_owner():
            require(isinstance(selected_task, asyncio.Task) and asyncio.current_task() is selected_task
                    and not selected_task.done() and not selected_task.cancelling()
                    and native_owner.running.get(issue.id) is attempt and native_owner._tasks.get(issue.id) is selected_task
                    and issue.id in native_owner.claimed and issue.id not in native_owner.completed
                    and issue.id not in native_owner._pending_gates
                    and issue.id not in getattr(native_owner, '_terminal_observed', {})
                    and native_owner.pool is not None and not native_owner.pool.is_paused(native_owner.project_name),
                    'authority_review_continuation_owner')
        verify_selected_owner()
        info = path.lstat()
        binding = item['workspace_binding']
        require(path == Path(binding['path']) and path.resolve(strict=True) == path
                and stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700 and info.st_uid == os.geteuid()
                and (info.st_dev, info.st_ino) == (binding['device'], binding['inode']),
                'authority_review_continuation_workspace')
        _verify_source_checkout(path, grant.source, item['git_config_sha256'])
        settlement_path = path / '.stokowski/settlement.json'
        require(settlement_path.resolve(strict=True) == settlement_path
                and decode(settlement_path.read_bytes(), limit=64_000) == record,
                'authority_review_continuation_settlement_changed')
        raw, report_body = await asyncio.to_thread(composition._successor_report_original,
                current.lease.fence, author, issue, run, scope, path)
        report = parse_assessment_report(raw)
        require(report.get('verdict') == 'approve' and attempt.result_text == _native_report(raw.decode())
                and attempt.report == report and record.get('report') == report
                and attempt.report_posted is True and record.get('report_posted') is True,
                'authority_review_continuation_report')
        require(await asyncio.to_thread(composition.observe_stage_report,
                current.lease.fence, author, report_body) is not None,
                'authority_review_continuation_report_unknown')
        original_id = composition._linear_original_id(current.lease.fence, author,
                '_announce_review_state', 'comment')
        body = orchestration.make_state_comment(state='independent-review', run=run,
                workflow=native_owner._workflow_name_for(issue))
        prefix, human = body.split('\n\n', 1)
        marker = decode(prefix[len('<!-- stokowski:state '):-len(' -->')].encode(), limit=8192)
        permit = composition._recipient_execution.get()
        if permit is not None:
            body = composition._retain_tracking_clock(current, issue.id, original_id, body,
                    prefix, human, marker, '.review-state-clock')
        else:
            with _handoff_directory(path / '.git/uif-original-effects') as fd:
                clock_raw = _retained_handoff_bytes(fd, original_id + '.review-state-clock', 8192)
                prior_operation = _retained_handoff_bytes(fd, original_id + '.linear', 8192)
            clock = decode(clock_raw, limit=8192)
            stamp, prior = marker['timestamp'], clock.get('timestamp')
            field = f'"timestamp": "{stamp}"'
            semantic = prefix.replace(field, '"timestamp": null', 1) + '\n\n' + human
            require(type(prior) is str and re.fullmatch(
                    r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{6})?\+00:00', prior)
                    and clock == {'fence':asdict(current.lease.fence), 'original_id':original_id,
                        'semantic_sha256':sha256(semantic.encode()).hexdigest(), 'timestamp':prior}
                    and clock_raw == wire(clock), 'authority_review_tracking_clock_original')
            body = prefix.replace(field, f'"timestamp": "{prior}"', 1) + '\n\n' + human
        operation = composition._linear_operation(current.lease.fence, author,
                '_announce_review_state', 'comment', {'body':body})
        if permit is not None:
            permit.require_actor(owner_only=True)
            permit.review_body = body
            token = composition._slot.set('_announce_review_state')
            try:
                await _LinearClient(None, composition).post_comment(issue.id, body)
            finally:
                composition._slot.reset(token)
        else:
            # A cold reader can recover an already sent original, never mint a permit or send.
            require(prior_operation == wire(asdict(operation)), 'authority_review_tracking_original')
        receipt = composition.remote.transport.request('/v1/linear/receipt',
                {'operation':asdict(operation)}, allow_absent=True)
        require(receipt is not None, 'authority_successor_review_tracking_outcome_unknown')
        composition._verified_terminal(operation, receipt)
        native_owner._announced_states.add((issue.id, 'independent-review', run))
        claim = composition.remote.read_claim('OffMenu', author, True)
        require(claim is not None and claim.attempt_id == author and claim.lease.fence == current.lease.fence
                and composition.remote.clock().timestamp() < claim.lease.expires_at,
                'authority_review_continuation_current')
        require(decode(settlement_path.read_bytes(), limit=64_000) == record,
                'authority_review_continuation_settlement_changed')
        # Preserve one original preimage before native can mark its local transition attempted.
        preimage = dict(record)
        for key in ('attempted', 'error'):
            preimage.pop(key, None)
        preimage['phase'] = 'transition'
        frozen = {'schema':'uif.marked-review-continuation/1', 'fence':asdict(claim.lease.fence),
                  'attempt_id':author, 'report_body_sha256':sha256(report_body.encode()).hexdigest(),
                  'tracking_operation':asdict(operation), 'tracking_body':body, 'settlement':preimage}
        if permit is not None:
            _retain_handoff_original(path / '.git/uif-original-effects',
                    original_id + '.review-continuation', wire(frozen), 64_000)
        else:
            with _handoff_directory(path / '.git/uif-original-effects') as fd:
                require(_retained_handoff_bytes(fd, original_id + '.review-continuation', 64_000) == wire(frozen),
                        'authority_review_continuation_preimage')

        def verify_local():
            verify_selected_owner()
            require(attempt.settlement_record is record and native_owner._issue_state_runs.get(issue.id, 1) == run
                    and native_owner._issue_current_state.get(issue.id) in ('investigate', 'independent-review')
                    and composition.remote.clock().timestamp() < claim.lease.expires_at
                    and digest(composition.installation()['assignments'].get(issue.id)) == item_sha
                    and composition.assignment('OffMenu', issue.id, scope) == grant,
                    'authority_review_continuation_owner')
            current_info = path.lstat()
            require(path.resolve(strict=True) == path and current_info.st_uid == os.geteuid()
                    and stat.S_IMODE(current_info.st_mode) == 0o700
                    and (current_info.st_dev, current_info.st_ino) == (binding['device'], binding['inode']),
                    'authority_review_continuation_workspace')
            _verify_source_checkout(path, grant.source, item['git_config_sha256'])
        await native_owner._publication_current_issue(issue)
        current_now = composition.remote.read_claim('OffMenu', author, True)
        require(current_now is not None and current_now.attempt_id == author
                and current_now.lease.fence == claim.lease.fence
                and composition.remote.clock().timestamp() < current_now.lease.expires_at,
                'authority_review_continuation_current')
        verify_local()
        require(decode(settlement_path.read_bytes(), limit=64_000) == record,
                'authority_review_continuation_settlement_changed')
        _verify_source_checkout(path, grant.source, item['git_config_sha256'])
        verify_local()
        if record.get('attempted'):
            # An existing exact retry proves the only local scheduling effect already happened.
            retry = native_owner.retry_attempts.get(issue.id)
            expected_context = (native_owner._workflow_name_for(issue), 'independent-review', run, scope)
            require(record.get('phase') == 'transition' and retry is not None
                    and getattr(retry, 'native_context', None) == expected_context
                    and native_owner._issue_current_state.get(issue.id) == 'independent-review',
                    'authority_review_local_attempt_unknown')
            record['phase'] = 'complete'
            native_owner._save_settlement(issue, record)
            attempt.status = record.get('original_status', 'controller-settled')
            native_owner._finish_worker_bookkeeping(issue, attempt)
            return True
        require(record.get('phase') == 'transition', 'authority_review_continuation_phase')
        active = advancing_review.set((verify_local, native_owner, issue, run, record))
        contexts = (composition._recipient_execution, composition._running)
        tokens = [context.set(None) for context in contexts]
        try:
            result = await original_settle(native_owner, issue, attempt)
            if result is True and record.get('phase') == 'complete':
                # Native completion owns scheduling/bookkeeping. Retain its exact private bytes
                # for the same fence before the existing retry can prepare independent review.
                try:
                    require(asyncio.current_task() is selected_task and not selected_task.cancelling()
                            and issue.id not in native_owner.running and issue.id not in native_owner._tasks
                            and native_owner._issue_current_state.get(issue.id) == 'independent-review'
                            and native_owner._issue_state_runs.get(issue.id, 1) == run
                            and decode(settlement_path.read_bytes(), limit=64_000) == record
                            and digest(composition.installation()['assignments'].get(issue.id)) == item_sha
                            and composition._seen_fences.get(issue.id) == claim.lease.fence,
                            'authority_review_settled_custody')
                    now = composition.remote.read_claim('OffMenu', author, True)
                    require(now is not None and now.attempt_id == author and now.lease.fence == claim.lease.fence
                            and composition.remote.clock().timestamp() < now.lease.expires_at
                            and composition.verify_workspace(native_owner, issue, grant) == path,
                            'authority_review_settled_fence')
                    composition._private_postimages[issue.id] = workspace_recovery_digest(path)
                except (OSError, Hold):
                    orchestration.logger.warning('Native review settled; private checkpoint refresh awaiting reconciliation')
            return result
        finally:
            for context, token in zip(contexts, tokens):
                context.reset(token)
            advancing_review.reset(active)

    async def settle_read_only(owner, issue, attempt, grant, original):
        from .read_only_settlement import accepted_completion

        record = attempt.settlement_record
        if record.get('phase') != 'report-unknown':
            return None
        no_write = await asyncio.to_thread(composition.current_no_write, original)
        if not no_write:
            require('no_write_report_suppressed' not in record, 'authority_read_only_grant_changed')
            return None
        # Re-entering settlement can happen after the author turn's final
        # custody check.  Use the existing same-fence ``current`` cadence
        # before exposing a candidate to the independent reviewer, so the
        # candidate and the completion read carry the live lease rather than
        # an expired copy retained at author start.  This neither admits work
        # nor creates a timer: ``current`` is the established renewal path.
        try:
            current = await asyncio.to_thread(composition.current, issue.id)
        except HistoricalClaimRequired:
            # The outer settlement wrapper has the sole historical recovery
            # path.  Preserve the locally retained terminal; do not turn this
            # into a fresh claim or a replay.
            raise _HistoricalSettlementRequired('authority_historical_original_required') from None
        require(current.project == original.project == owner.project_name
                and current.attempt_id == original.attempt_id == attempt.session_id
                and current.lease.fence == original.lease.fence
                and composition.remote.clock().timestamp() < current.lease.expires_at,
                'authority_read_only_settlement_claim_changed')
        # ``settlement_context`` is task-local, but its pair is the authority
        # input for every helper below.  Replace only its lease copy after the
        # exact same-fence verification; cold/reconstructed ticks re-read it
        # through their existing settlement context.
        composition._running.set((grant, current))
        original = current
        if composition._ordinary_completion_recovery_enabled:
            await asyncio.to_thread(composition.retain_ordinary_completion_candidate,
                                    owner, issue, attempt, grant, original)
        path, expected = await asyncio.to_thread(
            composition.read_only_completion_inputs, owner, issue, attempt, grant, original)
        attested = await asyncio.to_thread(composition.remote.transport.request, '/v1/completion/read',
            {'current': asdict(original.lease)}, allow_absent=True)
        if not accepted_completion(attested, original.lease.fence, expected):
            attempt.error = 'Read-only result awaits exact independent acceptance; no model replay'
            if (attested is None and ordinary_completion_signal is not None
                    and grant.expected_grant_sha256 is not None and original.project == owner.project_name
                    and original.attempt_id == attempt.session_id and grant.attempts == (original.attempt_id,)):
                run = record['run']
                signal = OrdinaryCompletionSignal(owner.project_name, original.lease.fence,
                    original.attempt_id, grant.claim(composition.remote.identity).request_id,
                    grant.expected_grant_sha256, grant.scope_sha256, run, expected)

                def submit_signal():
                    require((path, expected) == composition.read_only_completion_inputs(
                                owner, issue, attempt, grant, original)
                            and composition.current_no_write(original)
                            and owner.running.get(issue.id) is attempt and attempt.settlement_record is record
                            and record.get('run') == run,
                            'authority_ordinary_completion_signal_original_changed')
                    _signal_ordinary_completion(path, signal, ordinary_completion_signal)

                try:
                    await asyncio.to_thread(submit_signal)
                except Exception:
                    # No retry or exception details from the external port.
                    # Only authoritative completion readback can settle later.
                    orchestration.logger.warning('Ordinary completion signal unavailable for %s', issue.identifier)
            return False
        require((path, expected) == await asyncio.to_thread(
                    composition.read_only_completion_inputs, owner, issue, attempt, grant, original)
                and await asyncio.to_thread(composition.current_no_write, original)
                and owner.running.get(issue.id) is attempt and attempt.settlement_record is record,
                'authority_read_only_settlement_owner_changed')
        key = grant.claim(composition.remote.identity).request_id
        _retain_handoff_original(path / '.git/uif-original-effects', key + '.read-only-completion',
                                 expected.encode('ascii'), 64)
        composition.retain_settled(grant, original, path)
        # This is NOT the native terminal transition (which writes Linear).
        # Commit the no-write disposition before ordinary bookkeeping/refill.
        record.update(phase='complete', no_write_completion_sha256=expected)
        try:
            owner._save_settlement(issue, record)
        except Exception:
            record.pop('no_write_completion_sha256', None)
            record['phase'] = 'report-unknown'
            raise
        attempt.error = None
        attempt.status = 'succeeded'
        owner._finish_worker_bookkeeping(issue, attempt)
        try:
            receipt = await asyncio.to_thread(composition.try_release, grant, path)
        except (Hold, OSError, ValueError, KeyError):
            # Existing reconciliation observes the same immutable completion.
            orchestration.logger.warning('Read-only original settled; shared release pending for %s', issue.identifier)
        else:
            broker = composition._ordinary_native_broker
            if (broker is not None and receipt is not None
                    and accepted_completion(asdict(receipt.completion), original.lease.fence, expected)):
                try:
                    broker.refill_after_settlement(owner)
                except Hold:
                    # A changed owner must reconcile through its normal tick.
                    orchestration.logger.warning('Ordinary refill awaits the current owner for %s', issue.identifier)
        return True

    async def settle_admin_assess(owner, issue, attempt, grant, original):
        from .read_only_settlement import accepted_completion

        record = attempt.settlement_record
        run = owner._issue_state_runs.get(issue.id, 1)
        text = record.get('result_text')
        raw = text.encode('utf-8') if type(text) is str else b''
        intent, receipt = record.get('provider_intent'), record.get('provider_receipt')
        failed_original = 'assessment_terminal_failure' in record
        require(record.get('assess_only') is True and record.get('phase') == 'report-unknown'
                and record.get('state') == 'assess' and record.get('run') == run
                and record.get('scope_sha256') == grant.scope_sha256
                and record.get('session_id') == original.attempt_id
                and record.get('report_posted') is False and not record.get('attempted')
                and record.get('expected_report_body') is None and not record.get('publication_event')
                and type(intent) is dict and intent.get('role') == 'assess',
                'authority_assess_only_retained_result')
        if failed_original:
            from ..native_model_adapter import OpenAIAssessTerminalFailure, TurnKey
            from ..stokowski_native_assess_recovery import validate_locator, validate_terminal_failure
            failure = record['assessment_terminal_failure']
            require(type(failure) is dict and record.get('original_status') == 'failed'
                    and not raw and record.get('assessment_result_sha256') is None
                    and receipt is None, 'authority_assess_only_retained_failure')
            locator = validate_locator(record.get('assess_original'), intent)
            turn = TurnKey(issue.id, 'assess', run, record['assess_attempt'],
                           intent['invocation'], intent['client'], intent['model'])
            typed = OpenAIAssessTerminalFailure(turn, failure['attempt_key'], failure['original'],
                       failure['http_status'], failure['response_sha256'], failure['reason'])
            require(failure == validate_terminal_failure(typed, locator, turn),
                    'authority_assess_only_retained_failure')
            from .assess_only_completion import render
            result_sha = digest(failure)
        else:
            require(record.get('original_status') == 'succeeded' and 0 < len(raw) <= 256 * 1024
                    and sha256(raw).hexdigest() == record.get('assessment_result_sha256')
                    and type(receipt) is dict and bool(receipt.get('session_id'))
                    and receipt == dict(intent, session_id=receipt['session_id']),
                    'authority_assess_only_retained_result')
            result_sha = sha256(raw).hexdigest()
        path = composition.verify_workspace(owner, issue, grant)
        require(await asyncio.to_thread(composition.current_no_write, original)
                and composition.bound_assess_only(owner, issue, attempt) is not None,
                'authority_assess_only_claim_changed')
        key = grant.claim(composition.remote.identity).request_id
        args = {'fence': asdict(original.lease.fence), 'attempt_id': original.attempt_id,
                'run': run, 'intent_sha256': digest(intent), 'result_sha256': result_sha}
        if failed_original:
            args['disposition'] = 'provider-terminal-failure'
            completion_schema = 'uif.assess-only-no-write-failure-completion/1'
            request_schema = 'uif.assess-only-failure-attestation/1'
        else:
            completion_schema = 'uif.assess-only-no-write-completion/1'
            request_schema = 'uif.assess-only-attestation/1'
        expected = digest({'schema': completion_schema, **args, 'report': {'kind': 'suppressed'}})
        request = dict(args, claim_request_id=key, grant_sha256=grant.expected_grant_sha256)
        request['request_id'] = digest({'schema': request_schema, **request})
        if failed_original:
            original_bytes = wire({'schema': 'uif.assess-only-failed-original/1',
                                   'control_request': request, 'intent': intent, 'failure': failure})
            # Validate with the enrolled Control renderer before publishing a
            # protected new document. Never replace a conflicting original.
            render(original_bytes, sha256(original_bytes).hexdigest(), asdict(original.lease))
        else:
            original_bytes = wire({'schema': 'uif.assess-only-result/1', 'control_request': request,
                                   'intent': intent, 'provider_receipt': receipt, 'result_text': text})
        directory = path / '.git/uif-original-effects'
        _retain_handoff_original(directory, key + '.assess-only-result', original_bytes, 512 * 1024)
        try:
            from .assess_only_completion import bind_assess_control_wake_sender
            from .ordinary_owner_transport import OwnerEndpoint
            wake = bind_assess_control_wake_sender(
                endpoint=OwnerEndpoint(Path('/run/uif-1348-7cf1f8ae/control/assess-wake.sock'),983),
                release_sha256='4f8391e0f79888112ca018ec0a04bf2dd4a157c73cda36c916a775e235d36491')
            await asyncio.to_thread(wake, original.attempt_id, key)
        except (Hold, OSError, ValueError, TimeoutError):
            pass  # Retained result is authoritative; observe before any retry.
        try:
            observed = await asyncio.to_thread(composition.remote.transport.request,
                '/v1/completion/read', {'current': asdict(original.lease)}, allow_absent=True)
        except Hold:
            observed = None
        if not accepted_completion(observed, original.lease.fence, expected):
            attempt.error = 'Assess-only result retained; awaits enrolled Control attestation'
            return False
        require(owner.running.get(issue.id) is attempt and attempt.settlement_record is record,
                'authority_assess_only_owner_changed')
        composition.retain_settled(grant, original, path)
        record.update(phase='complete', target=None, event=None, assess_only_completion_sha256=expected)
        try:
            owner._save_settlement(issue, record)
        except Exception:
            record['phase'] = 'report-unknown'
            record.pop('assess_only_completion_sha256', None)
            raise
        attempt.error = 'Assess original ended with a verified provider failure' if failed_original else None
        attempt.status = 'failed' if failed_original else 'succeeded'
        owner._finish_worker_bookkeeping(issue, attempt)
        owner.claimed.discard(issue.id)
        try:
            await asyncio.to_thread(composition.try_release, grant, path)
        except Hold:
            orchestration.logger.warning('Assess-only result settled; exact release pending for %s', issue.identifier)
        return True

    async def settle_bound(native_owner, issue, attempt):
        terminal = await terminal_recovery.resume(native_owner, issue, attempt)
        if terminal is not None:
            return terminal
        mark = composition.installation()['assignments'].get(issue.id, {}).get('fresh_assessment')
        if (mark is not None and attempt.state_name == 'investigate'
                and attempt.session_id == mark['attempt_id'].removesuffix('-assess') + '-investigate'):
            return await settle_marked_review(native_owner, issue, attempt, mark)
        if (composition._successor_native_worker_qualified and composition._successor_settlement_qualified
                and callable(composition._successor_stage_qualification)
                and attempt.state_name == 'assess' and isinstance(attempt.settlement_record, dict)
                and attempt.settlement_record.get('phase') in ('report-unknown', 'transition')
                and composition._recipient_execution.get() is None):
            mark = composition.installation()['assignments'].get(issue.id, {}).get('fresh_assessment')
            if mark is not None and mark['attempt_id'] == attempt.session_id:
                return await settle_approved_successor(native_owner, issue, attempt, attempt.settlement_record)
        with composition.settlement_context(native_owner, issue, attempt) as (grant, original):
            if (composition._admin_assessment.get() == issue.id
                    or attempt.settlement_record.get('assess_only') is True):
                require(composition.bound_assess_only(native_owner, issue, attempt) is not None,
                        'authority_assess_only_claim_changed')
                return await settle_admin_assess(native_owner, issue, attempt, grant, original)
            if composition.ordinary_read_only_context(native_owner, issue, attempt) is not None:
                result = await settle_read_only(native_owner, issue, attempt, grant, original)
                if result is not None:
                    return result
            record = attempt.settlement_record
            if attempt.state_name == 'assess' and record.get('phase') in {'report-unknown', 'transition'}:
                execution = composition._fresh_assessment.get()
                mark = composition.installation()['assignments'][issue.id].get('fresh_assessment')
                if ((execution is not None and execution.claim == original)
                        or (mark is not None and mark['attempt_id'] == original.attempt_id)):
                    # Native marks a transition attempted before entering it. Keep
                    # its original untouched until successor effects have authority.
                    if record['phase'] == 'report-unknown':
                        body = record.get('expected_report_body')
                        require(type(body) is str and bool(body), 'authority_assessment_report_unfrozen')
                        receipt = await asyncio.to_thread(composition.observe_stage_report,
                            original.lease.fence, original.attempt_id, body)
                        require(receipt is not None, 'authority_assessment_report_outcome_unknown')
                    attempt.error = 'Original assessment report awaits authorized native continuation'
                    return False
            result = await original_settle(native_owner, issue, attempt)
            if result is not True or attempt.settlement_record.get('phase') != 'complete':
                return result

            # Preserve the completed original even if its new receiving or
            # release step is unavailable. Reporting this as an unsettled
            # worker would invite the old native callback to replay it.
            path = native_owner._settlement_path(issue)
            try:
                normal = composition.normal_delivery_proof(issue.id)
                if normal is not None and attempt.settlement_record.get('target') in dict(normal.stage_attempts):
                    # Author and independent Review are accepted stages of the
                    # same issue. Preserve their claim for the exact admitted
                    # successor, instead of retiring the whole issue here.
                    composition._private_postimages[issue.id] = await asyncio.to_thread(
                        workspace_recovery_digest, path)
                    return result
                if attempt.state_name == 'independent-review':
                    target = native_owner._states_for(issue).get(attempt.settlement_record.get('target'))
                    destination = getattr(target, 'publication', None)
                    authority = native_owner._delivery_authority(destination) if destination else None
                    if authority and authority.get('role') == 'publish':
                        # Only the launcher's protected marked source-free reviewer route keeps
                        # this claim for its publish agent. Mutable local RECORD is never a classifier.
                        item = composition.installation()['assignments'][issue.id]
                        mark = item.get('fresh_assessment')
                        author = (mark['attempt_id'].removesuffix('-assess') + '-investigate'
                                  if type(mark) is dict else None)
                        review_stage = native_owner._states_for(issue).get('independent-review')
                        source_free_route = (author is not None and original.attempt_id == author + '-auto-review'
                            and item.get('review_of', {}).get(original.attempt_id) == author
                            and author in grant.attempts and original.attempt_id in grant.attempts
                            and not item.get('source_overlays') and review_stage is not None
                            and type(review_stage.publication) is dict
                            and review_stage.publication.get('role') == 'review')
                        if source_free_route:
                            def retain_completed_bytes():
                                task = native_owner._tasks.get(issue.id)
                                require(issue.id not in native_owner.running and (task is None or task.done())
                                        and composition.verify_workspace(native_owner, issue, grant) == path,
                                        'authority_source_free_completed_custody')
                                current = composition.current(issue.id)
                                require(current.attempt_id == original.attempt_id
                                        and current.lease.fence == original.lease.fence,
                                        'authority_source_free_completed_fence')
                                composition._private_postimages[issue.id] = workspace_recovery_digest(path)
                            # A completed native stage's byte snapshot is not publication permission.
                            # The admitted publish attempt still runs its normal authenticated preflight.
                            retain_completed_bytes()
                            try:
                                selected = await native_owner._accepted_publication(path, issue,
                                        attempt.settlement_record['run'], authority)
                            finally:
                                # Never overwrite a newer attempt's checkpoint after this awaited read.
                                task = native_owner._tasks.get(issue.id)
                                if issue.id not in native_owner.running and (task is None or task.done()):
                                    retain_completed_bytes()
                            if not composition.requires_publisher(issue.id, selected):
                                require(selected['binding']['kind'] == 'source-free',
                                        'authority_unrecognized_publication_kind')
                                return result
                        composition.prepare_handoff(path, grant, original, attempt.settlement_record, destination)
                        if not await composition.receive_publisher(native_owner, issue, grant, original, path):
                            return result
                composition._private_postimages[issue.id] = await asyncio.to_thread(
                    workspace_recovery_digest, path)
                record = attempt.settlement_record
                if (attempt.state_name == 'assess' and record.get('event') == 'complete'
                        and record.get('target') == 'investigate' and record.get('report_posted') is True):
                    fresh = composition.installation()['assignments'][issue.id].get('fresh_assessment')
                    if fresh is not None and fresh['attempt_id'] == original.attempt_id:
                        # Native completed this stage. Its admitted investigation still
                        # needs the same issue claim and the authority's attempt CAS.
                        return result
                await asyncio.to_thread(composition.record_settled, grant, original, path)
            except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                # The retained native candidate and the original operation stay
                # available to the normal publisher/release reconciliation.
                # Never mask the original outcome or invent a successor.
                orchestration.logger.warning(
                    'Native settlement complete for %s; receiving pending (%s)',
                    issue.identifier, type(error).__name__)
            return result

    @wraps(original_preflight)
    async def preflight(native_owner, path, issue, run, authority):
        selected = await native_owner._accepted_publication(path, issue, run, authority)
        if composition.requires_publisher(issue.id, selected):
            # A publish-stage attempt does not acquire the original review
            # attempt or workspace. Its accepted owner handoff remains bound
            # to that original review, even after another stage is admitted.
            raise Hold('Reviewed source candidate awaits the existing sole publisher')
        normal = composition.normal_delivery_proof(issue.id)
        require(selected['binding']['kind'] == ('git' if normal is not None else 'source-free'),
                'authority_unrecognized_publication_kind')
        return await original_preflight(native_owner, path, issue, run, authority)

    @wraps(original_reconcile)
    async def reconcile(native_owner, *args, **kwargs):
        await composition.reconcile_originals(native_owner, orchestration.logger)
        return await original_reconcile(native_owner, *args, **kwargs)

    if original_bootstrap is not None:
        require(asyncio.iscoroutinefunction(original_bootstrap), 'authority_unrecognized_native_bootstrap')

        @wraps(original_bootstrap)
        async def prepare_project_environment(native_owner, path, env):
            if await composition.skip_protected_ordinary_bootstrap(native_owner, path):
                return env
            return await original_bootstrap(native_owner, path, env)

        owner._prepare_project_environment = prepare_project_environment
    owner._reconcile = reconcile
    slots['_publication_preflight'] = preflight
    owner._resume_settlement = settle
    orchestration.LinearClient = client
    for name, original in slots.items():
        setattr(owner, name, wrap(name, original))
