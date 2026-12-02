"""Durable Pool-owner preparation for authenticated ordinary no-write reviews."""

from dataclasses import asdict, dataclass
import fcntl
import os
from pathlib import Path
import stat

from ..handoff_store import Hold, decode, digest, require, wire
from .ordinary_guarded_evaluator import PreparedGuardedEvaluation
from .native_composition import _handoff_directory, _retain_handoff_original, _retained_handoff_bytes
from .ordinary_native_source import NativeReviewPreparation
from .ordinary_review_evidence import ProtectedOrdinaryResult
from .ordinary_review_journal import ReviewCustody, verified_review_verdict
from .ordinary_review_worker import ReviewEvaluationRequest

_SCHEMA = 'uif.ordinary-pool-review-preparation/1'
_LIMIT = 128 * 1024


@dataclass(frozen=True)
class OrdinaryReviewSource:
    """An already-authenticated source view, never a caller-selected path."""
    workspace: Path
    source_sha256: str  # Native projection digest, not SourcePin.tree.
    head: str
    branch: str

    def __post_init__(self):
        require(isinstance(self.workspace, Path) and self.workspace.is_absolute()
                and self.workspace != Path('/') and '..' not in self.workspace.parts
                and len(self.source_sha256) == 64 and all(type(v) is str and v for v in
                (self.source_sha256, self.head, self.branch)),
                'ordinary_pool_review_source')


@dataclass(frozen=True)
class OrdinaryPoolReviewTrust:
    """Installed Pool/capacity/policy inputs, outside every review request."""
    owner_uid: int
    pool_root: Path
    capacity: dict
    provider: dict
    host: dict
    resources: dict
    role_policy_sha256: str
    profile_sha256: str
    reviewer_uid: int
    operation_root: Path

    def __post_init__(self):
        require(type(self.owner_uid) is int and type(self.reviewer_uid) is int
                and self.owner_uid != self.reviewer_uid and isinstance(self.pool_root, Path)
                and self.pool_root.is_absolute() and self.pool_root != Path('/')
                and isinstance(self.operation_root, Path) and self.operation_root.is_absolute()
                and self.operation_root != Path('/')
                and type(self.capacity) is dict and type(self.resources) is dict
                and callable(self.provider) and callable(self.host)
                and all(type(v) is str and len(v) == 64 for v in
                        (self.role_policy_sha256, self.profile_sha256)), 'ordinary_pool_review_trust')


def lease_id(request):
    require(type(request) is ReviewEvaluationRequest, 'ordinary_pool_review_request')
    value = 'ordinary-review-' + digest({'schema': _SCHEMA, 'original_id': request.original_id})
    require(len(value) == 80, 'ordinary_pool_review_lease')
    return value


def _prepared(value, request):
    try:
        require(value['evaluation'] == asdict(request), 'ordinary_pool_review_prepared')
        result = PreparedGuardedEvaluation(request, value['reviewer_uid'], value['guard_sha256'],
            value['dropper_sha256'], value['runtime_sha256'], value['role_policy_sha256'],
            value['workspace'], value['directory'], value['runner_request'], value['runner_request_sha256'])
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_pool_review_prepared') from None
    require(asdict(result) == value, 'ordinary_pool_review_prepared')
    return result


class OrdinaryPoolReviewOwner:
    """Prepare once, observe/recover many times under the existing owner fence.

    The bound source and launch adapters are role-local installed code. Their
    signatures contain the exact request/current values only; no user can
    provide a command, path, Pool identity, policy, or lease.
    """
    def __init__(self, *, custody, trust, record_root, pool_class, prepare_launch,
                 admission_errors=()):
        require(type(custody) is ReviewCustody and type(trust) is OrdinaryPoolReviewTrust
                and isinstance(record_root, Path) and record_root.is_absolute() and record_root != Path('/')
                and callable(pool_class) and callable(prepare_launch)
                and isinstance(admission_errors, tuple)
                and all(isinstance(error, type) and issubclass(error, Exception)
                        for error in admission_errors)
                and custody.reviewer_uid == trust.reviewer_uid, 'ordinary_pool_review_binding')
        self.custody, self.trust, self.root = custody, trust, record_root
        self.pool_class, self.prepare_launch = pool_class, prepare_launch
        self.admission_errors, self._fences = admission_errors, {}

    def _path(self, request):
        require(type(request) is ReviewEvaluationRequest
                and request.original_id == digest({'schema':'uif.ordinary-review-run/1',
                    'signal':asdict(request.signal)}), 'ordinary_pool_review_original')
        return self.root / (request.original_id + '.json')

    def _hold_fence(self, request):
        prior = self._fences.get(request.original_id)
        if prior is not None:
            return prior
        root = self.trust.operation_root
        info = root.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == self.trust.owner_uid
                and stat.S_IMODE(info.st_mode) == 0o700, 'ordinary_pool_review_fence')
        path = root / (request.original_id + '.lock')
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            meta = os.fstat(fd)
            require(stat.S_ISREG(meta.st_mode) and meta.st_uid == self.trust.owner_uid
                    and meta.st_nlink == 1 and stat.S_IMODE(meta.st_mode) == 0o600,
                    'ordinary_pool_review_fence')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            os.close(fd); raise
        self._fences[request.original_id] = fd
        return fd

    def _release_fence(self, request):
        fd = self._fences.pop(request.original_id, None)
        if fd is None:
            return False
        try: fcntl.flock(fd, fcntl.LOCK_UN)
        finally: os.close(fd)
        return True

    def _current(self, request, current):
        require(type(request) is ReviewEvaluationRequest and type(current) is ProtectedOrdinaryResult
                and current.retained_signal == request.signal
                and request.evaluator_profile_sha256 == self.trust.profile_sha256,
                'ordinary_pool_review_current')
        self._path(request)
        pins = asdict(verified_review_verdict(self.custody, current, verdict=False)); del pins['accepted']
        require(digest(pins) == request.evidence_sha256, 'ordinary_pool_review_current')

    def _read(self, request):
        name = self._path(request).name
        try:
            with _handoff_directory(self.root) as fd:
                raw = _retained_handoff_bytes(fd, name, _LIMIT)
        except FileNotFoundError:
            return None
        item = decode(raw, limit=_LIMIT)
        require(raw == wire(item) and type(item) is dict and set(item) ==
                {'schema', 'request', 'lease_id', 'binding', 'prepared'} and item['schema'] == _SCHEMA
                and item['request'] == asdict(request) and item['lease_id'] == lease_id(request),
                'ordinary_pool_review_record')
        return item, _prepared(item['prepared'], request)

    def lookup(self, request):
        """Read only the exact durable prepared original; never admits Pool."""
        require(type(request) is ReviewEvaluationRequest, 'ordinary_pool_review_request')
        saved = self._read(request)
        return None if saved is None else saved[1]

    def _persist(self, request, lease, binding, prepared):
        raw = wire({'schema': _SCHEMA, 'request': asdict(request), 'lease_id': lease,
                    'binding': binding, 'prepared': asdict(prepared)})
        _retain_handoff_original(self.root, self._path(request).name, raw, _LIMIT)
        return prepared

    def prepare(self, preparation):
        """Prepare only the exact in-process Native preparation object."""
        require(type(preparation) is NativeReviewPreparation, 'ordinary_pool_review_preparation')
        request, current = preparation.request, preparation.current
        source = OrdinaryReviewSource(preparation.workspace, preparation.source_sha256,
                                      preparation.source.head, preparation.source.branch)
        self._current(request, current)
        saved = self._read(request)
        if saved is not None: return saved[1]
        require(os.getuid() == os.geteuid() == self.trust.owner_uid, 'ordinary_pool_review_owner')
        self._hold_fence(request)
        try:
            self._current(request, current)
            saved = self._read(request)
            if saved is not None: return saved[1]
            lease = lease_id(request)
            require(type(source) is OrdinaryReviewSource and source.workspace.is_dir(),
                    'ordinary_pool_review_source')
            binding = {'branch':source.branch, 'head':source.head, 'owner':'ordinary-reviewer',
                'write_roots':[], 'resources':self.trust.resources,
                'task_sha256':digest(asdict(request)), 'mode':'native-review-read-only',
                'read_roots':[str(source.workspace)], 'source_sha256':source.source_sha256}
            # Seal before capacity mutation. On a transient provider failure
            # no Pool row was created and the held fence is closed below.
            prepared = self.prepare_launch(preparation, lease, binding)
            require(type(prepared) is PreparedGuardedEvaluation and prepared.evaluation == request
                    and prepared.reviewer_uid == self.trust.reviewer_uid
                    and prepared.role_policy_sha256 == self.trust.role_policy_sha256,
                    'ordinary_pool_review_launch')
            try:
                admitted = self.pool_class(self.trust.pool_root, self.trust.capacity).admit(
                    lease, binding, self.trust.provider(), self.trust.host())
            except self.admission_errors as error:
                # The installed Pool is the authority for capacity and source
                # admission.  Its explicit refusal is a recoverable hold of
                # this original, not a transport crash or a substitute claim.
                raise Hold('ordinary_pool_review_pool_admission') from error
            require(type(admitted) is dict and admitted.get('id') == lease
                    and admitted.get('binding') == binding and admitted.get('fingerprint') == digest(binding)
                    and admitted.get('status') == 'running' and admitted.get('reused') in (False, True),
                    'ordinary_pool_review_admission')
            return self._persist(request, lease, binding, prepared)
        except BaseException:
            # No helper has started until a durable record exists; a failed
            # pre-admission stage cannot retain a Native operation lock.
            self._release_fence(request)
            raise

    def settle(self, request, terminal):
        saved = self._read(request)
        require(saved is not None and type(terminal) is dict and set(terminal) == {
            'state', 'request_sha256', 'receipt_sha256', 'exit_code', 'terminal'},
            'ordinary_pool_review_settle')
        record, prepared = saved
        state, exit_code, observed = terminal['state'], terminal['exit_code'], terminal['terminal']
        require(((state == 'exited-clean' and type(exit_code) is int)
                    or (state == 'refused-before-fork' and exit_code is None))
                and terminal['request_sha256'] == prepared.runner_request['launch_sha256']
                and type(observed) is dict and observed.get('state') == state
                and observed.get('request') == terminal['request_sha256']
                and observed.get('exit_code') == exit_code
                and digest(observed) == terminal['receipt_sha256'],
                'ordinary_pool_review_settle')
        outcome = 'succeeded' if state == 'exited-clean' and exit_code == 0 else 'failed'
        self.pool_class(self.trust.pool_root, self.trust.capacity).finish(record['lease_id'], True, outcome)
        self._release_fence(request)
