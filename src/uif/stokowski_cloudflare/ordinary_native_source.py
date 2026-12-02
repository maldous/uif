"""Live-only native completion recovery source for commissioned role listeners.

This deliberately has no ledger, HTTP, or serialized fallback. A completion
candidate consists of private in-process references that only the selected
Native lifecycle can retain while it is handling that exact original.
"""

import asyncio
from dataclasses import asdict, dataclass
from hashlib import sha256
import inspect
import os
from pathlib import Path
import stat
from threading import RLock

from ..effect_authority import Scope, SourcePin, pinned_sha
from ..handoff_store import Hold, digest, require
from ..quota_handoff import LinearKey
from .shared_admission import NativeClaim
from .ordinary_completion_recovery import CompletionRecoveryPage, bind_native_completion_recovery_source
from .ordinary_admission_evidence import CurrentOrdinaryIssue, CurrentOrdinarySource
from .launcher import OrdinaryAdmissionCandidate


_SETTLEMENT_WAKE_LIMIT = 64


def _raw_candidate_tracker_hold(error):
    """Return a bounded public disposition for a private tracker failure.

    The native evidence socket must not disclose a Linear payload, exception
    text, or scheduler internals. It can distinguish identity, eligibility,
    owner-loop wait, and read failures for safe retry decisions.
    """
    if isinstance(error, TimeoutError):
        return 'ordinary_native_raw_candidate_tracker_wait'
    if isinstance(error, Hold):
        reason = str(error)
        if reason in ('ordinary_native_raw_candidate_tracker_identity',
                      'ordinary_native_raw_candidate_tracker_eligibility',
                      'ordinary_native_raw_candidate_tracker_wait',
                      'ordinary_native_raw_candidate_tracker_read'):
            return reason
        if reason == 'ordinary_native_raw_candidate_tracker':
            return 'ordinary_native_raw_candidate_tracker_identity'
        if reason == 'ordinary_native_raw_candidate_ineligible':
            return 'ordinary_native_raw_candidate_tracker_eligibility'
    return 'ordinary_native_raw_candidate_tracker_read'


@dataclass(frozen=True)
class ApprovedNativeScope:
    """Separately approved scope facts; never inferred from a Linear state."""

    scope: Scope
    source: SourcePin
    installation_sha256: str
    coordinator_epoch: int
    eligible: bool

    def __post_init__(self):
        require(type(self.scope) is Scope and type(self.source) is SourcePin
                and self.scope.key.issue_id
                and type(self.coordinator_epoch) is int and self.coordinator_epoch > 0
                and type(self.eligible) is bool, 'ordinary_native_approved_scope')
        pinned_sha(self.installation_sha256)


@dataclass(frozen=True)
class NativeReviewPreparation:
    """Native-selected exact inputs for a local Pool-owner preparer.

    This is an in-process Native-to-Pool-owner value, never guard-source wire
    data.  Thus it can contain the Native-selected private workspace while no
    remote caller gets to supply or read that path.
    """

    request: object
    current: object
    signal: object
    source: SourcePin
    source_sha256: str
    claim: NativeClaim
    workspace: Path
    workspace_projection_sha256: str

    def __post_init__(self):
        from .native_composition import OrdinaryCompletionSignal
        from .ordinary_review_evidence import ProtectedOrdinaryResult
        from .ordinary_review_worker import ReviewEvaluationRequest
        require(type(self.request) is ReviewEvaluationRequest and type(self.current) is ProtectedOrdinaryResult
                and self.request.signal == self.signal and self.current.retained_signal == self.signal
                and type(self.signal) is OrdinaryCompletionSignal and type(self.source) is SourcePin
                and type(self.claim) is NativeClaim and self.claim.lease.fence == self.signal.fence
                and self.source == self.signal.fence.source and isinstance(self.workspace, Path)
                and self.workspace.is_absolute() and self.source_sha256 == digest(asdict(self.source)),
                'ordinary_native_review_preparation')
        pinned_sha(self.source_sha256)
        pinned_sha(self.workspace_projection_sha256)


@dataclass(frozen=True)
class HistoricalOrdinaryReviewProof:
    """An exact protected Control read of an expired no-write original.

    This is deliberately only a claim proof.  It does not contain a reviewer
    decision, a new lease, or permission to publish.  The fixed Control
    binding obtains the value from ``/v1/claim/historical`` and passes it
    in-process to Native together with the retained author objects.
    """

    signal: object
    control_epoch: int
    historical_binding_sha256: str

    def __post_init__(self):
        from .native_composition import OrdinaryCompletionSignal

        require(type(self.signal) is OrdinaryCompletionSignal
                and type(self.control_epoch) is int
                and self.control_epoch >= self.signal.fence.coordinator_epoch,
                'ordinary_historical_review_proof')
        proof_body = {
            'fence': asdict(self.signal.fence),
            'attempt_id': self.signal.attempt_id,
            'claim_request_id': self.signal.claim_request_id,
            'grant_sha256': self.signal.grant_sha256,
        }
        require(pinned_sha(self.historical_binding_sha256) == digest({
            'schema': 'uif.historical-no-write-claim/1', **proof_body}),
            'ordinary_historical_review_proof')


@dataclass(frozen=True)
class HistoricalOrdinaryReviewBootstrap:
    """Exact one-case Native and Control records for a historical review.

    Both records are protected read-only inputs created before this adapter is
    called.  Parsing them does not reserve a Pool slot or create a review
    intent.  In particular, a Control proof without the matching retained
    author bytes remains insufficient to reach a provider.
    """

    proof: HistoricalOrdinaryReviewProof
    review_original_id: str
    native_original_id: str
    intent_sha256: str
    result_sha256: str
    authority_installation_sha256: str
    control_identity: object
    operator_record: str

    def __post_init__(self):
        from ..effect_authority import AuthorityIdentity
        from ..quota_handoff import token

        require(type(self.proof) is HistoricalOrdinaryReviewProof
                and type(self.control_identity) is AuthorityIdentity
                and type(self.operator_record) is str and self.operator_record.startswith('https://linear.app/'),
                'ordinary_historical_review_bootstrap')
        for value in (self.review_original_id, self.native_original_id):
            pinned_sha(value)
        for value in (self.intent_sha256, self.result_sha256, self.authority_installation_sha256):
            pinned_sha(value)
        token(self.control_identity.session_id)
        signal = self.proof.signal
        require((self.control_identity.authority_id, self.control_identity.deployment_sha256,
                 self.control_identity.policy_sha256) == (signal.fence.authority_id,
                    signal.fence.deployment_sha256, signal.fence.policy_sha256)
                and self.control_identity.session_id != signal.fence.owner_session,
                'ordinary_historical_review_bootstrap_realm')


@dataclass(frozen=True)
class HistoricalNativeReviewCustody:
    """Cold, immutable Native custody for one expired author original.

    This deliberately contains no synthetic owner, task, current claim, or
    reviewer outcome.  The original lease is historical evidence only; the
    matching Control proof is what permits a first independent review.
    """

    bootstrap: HistoricalOrdinaryReviewBootstrap
    assignment: object
    original: object
    workspace: Path
    assignment_path: Path

    def __post_init__(self):
        from .remote_authority import NativeAssignment
        from .shared_admission import NativeClaim

        signal = self.bootstrap.proof.signal
        require(type(self.assignment) is NativeAssignment and type(self.original) is NativeClaim
                and isinstance(self.workspace, Path) and self.workspace.is_absolute()
                and isinstance(self.assignment_path, Path) and self.assignment_path.is_absolute()
                and self.assignment.scope == signal.fence.scope
                and self.assignment.source == signal.fence.source
                and self.assignment.expected_grant_sha256 == signal.grant_sha256
                and self.original.project == signal.project and self.original.attempt_id == signal.attempt_id
                and self.original.lease.fence == signal.fence,
                'ordinary_historical_review_custody')


def _read_root_immutable(path, *, limit):
    path = Path(path)
    require(path.is_absolute() and path.resolve(strict=True) == path,
            'ordinary_historical_review_bootstrap_path')
    for parent in path.parents:
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                'ordinary_historical_review_bootstrap_directory')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                and not info.st_mode & 0o222 and 0 < info.st_size <= limit,
                'ordinary_historical_review_bootstrap_custody')
        raw = os.read(fd, limit + 1)
        require(len(raw) == info.st_size and info == os.fstat(fd),
                'ordinary_historical_review_bootstrap_changed')
        return raw
    finally:
        os.close(fd)


def read_historical_ordinary_review_bootstrap(native_input, control_proof):
    """Decode bounded root-protected historical-review records fail-closed."""
    from ..effect_authority import AuthorityIdentity
    from ..shared_issue_coordinator import _fence
    from .native_composition import OrdinaryCompletionSignal

    native_raw = _read_root_immutable(native_input, limit=8192)
    control_raw = _read_root_immutable(control_proof, limit=8192)
    from ..handoff_store import decode, wire
    native = decode(native_raw, limit=8192)
    control = decode(control_raw, limit=8192)
    native_keys = {'schema', 'review_original', 'native_original', 'signal', 'intent_sha256',
                   'result_sha256', 'signal_sha256', 'authority_installation_sha256', 'realm_epoch'}
    control_keys = {'schema', 'operator_record', 'native_input_sha256', 'review_original',
                    'claim_request_id', 'control_identity', 'no_write', 'historical_binding_sha256'}
    require(type(native) is dict and native.keys() == native_keys
            and native.get('schema') == 'uif.bootstrap-historical-review-input/1'
            and type(control) is dict and control.keys() == control_keys
            and control.get('schema') == 'uif.bootstrap-historical-review-proof/1'
            and control.get('no_write') is True and control['native_input_sha256'] == digest(native),
            'ordinary_historical_review_bootstrap_shape')
    signal_body = dict(native['signal']) if type(native['signal']) is dict else None
    require(signal_body is not None and signal_body.get('fence') is not None, 'ordinary_historical_review_bootstrap_signal')
    signal_body['fence'] = _fence(signal_body['fence'])
    signal = OrdinaryCompletionSignal(**signal_body)
    require(native['signal_sha256'] == digest(asdict(signal))
            and native['realm_epoch'] == signal.fence.coordinator_epoch
            and control['claim_request_id'] == signal.claim_request_id
            and control['review_original'] == native['review_original'],
            'ordinary_historical_review_bootstrap_binding')
    proof = HistoricalOrdinaryReviewProof(signal, native['realm_epoch'], control['historical_binding_sha256'])
    return HistoricalOrdinaryReviewBootstrap(
        proof, native['review_original'], native['native_original'], native['intent_sha256'],
        native['result_sha256'], native['authority_installation_sha256'],
        AuthorityIdentity(**control['control_identity']), control['operator_record'])


def read_historical_native_review_custody(*, bootstrap, assignment_path, lease_path):
    """Join a protected assignment and historical lease to the bootstrap.

    The lease record is generated by the enrolled Native authority reader,
    not by this source.  Its expiry is preserved verbatim and is never treated
    as a live lease or renewed here.
    """
    from ..effect_authority import AuthorityIdentity
    from ..shared_issue_coordinator import _lease
    from .native_provisioned_assignments import verify_record
    from .remote_authority import NativeAssignment
    from .shared_admission import NativeClaim
    from ..handoff_store import decode

    require(type(bootstrap) is HistoricalOrdinaryReviewBootstrap,
            'ordinary_historical_review_custody_bootstrap')
    signal = bootstrap.proof.signal
    assignment_raw = _read_root_immutable(assignment_path, limit=64_000)
    assignment_data = decode(assignment_raw, limit=64_000)
    require(type(assignment_data) is dict and type(assignment_data.get('authority')) is dict,
            'ordinary_historical_review_custody_assignment')
    identity = AuthorityIdentity(**assignment_data['authority'])
    assignment_record = verify_record(assignment_raw, signal.fence.scope.key.issue_id,
        schema='uif.stokowski-ordinary-provisioning/1', limit=64_000, identity=identity,
        epoch=bootstrap.proof.control_epoch, workspace_id=signal.fence.scope.key.workspace_id)
    data = assignment_record['assignment']
    assignment = NativeAssignment(signal.fence.scope, SourcePin(**data['source']),
        data['reconstruction_sha256'], data['scope_sha256'], bootstrap.proof.control_epoch,
        tuple(data['attempts']), expected_grant_sha256=assignment_record['grant_sha256'])
    require(identity.authority_id == signal.fence.authority_id
            and identity.deployment_sha256 == signal.fence.deployment_sha256
            and identity.policy_sha256 == signal.fence.policy_sha256
            and assignment.claim(identity).request_id == signal.claim_request_id
            and assignment_data['installation_sha256'] == bootstrap.authority_installation_sha256
            and assignment.scope_sha256 == signal.scope_sha256,
            'ordinary_historical_review_custody_assignment')
    lease_raw = _read_root_immutable(lease_path, limit=8192)
    lease_record = decode(lease_raw, limit=8192)
    expected_bootstrap = digest({
        'native_input_sha256': digest(decode(_read_root_immutable(
            Path(lease_path).parent / 'native-verified-input.json', limit=8192), limit=8192)),
        'control_proof_sha256': digest(decode(_read_root_immutable(
            Path(lease_path).parent / 'control-verified-proof.json', limit=8192), limit=8192)),
    })
    require(type(lease_record) is dict and lease_record.keys() == {
        'schema', 'project', 'attempt_id', 'lease', 'assignment_sha256', 'bootstrap_sha256'}
            and lease_record['schema'] == 'uif.bootstrap-historical-review-lease/1'
            and lease_record['project'] == signal.project and lease_record['attempt_id'] == signal.attempt_id
            and lease_record['assignment_sha256'] == sha256(assignment_raw).hexdigest()
            and lease_record['bootstrap_sha256'] == expected_bootstrap,
            'ordinary_historical_review_custody_lease')
    lease = _lease(lease_record['lease'])
    require(lease_record['lease'] == asdict(lease) and lease.fence == signal.fence,
            'ordinary_historical_review_custody_lease')
    workspace = Path(data['workspace_binding']['path'])
    info = workspace.stat()
    require(workspace.resolve(strict=True) == workspace and workspace.is_dir()
            and (info.st_dev, info.st_ino) == (data['workspace_binding']['device'],
                                                data['workspace_binding']['inode'])
            and not info.st_mode & 0o077,
            'ordinary_historical_review_custody_workspace')
    return HistoricalNativeReviewCustody(bootstrap, assignment,
                                         NativeClaim(signal.project, signal.attempt_id, lease), workspace,
                                         Path(assignment_path))


def read_historical_review_request(*, custody, request_path):
    """Read the UID883-sealed request; this does not author a decision."""
    from .ordinary_review_worker import ReviewEvaluationRequest
    from ..effect_authority import AuthorityIdentity
    from ..shared_issue_coordinator import _fence
    from .native_composition import OrdinaryCompletionSignal
    from ..handoff_store import decode

    require(type(custody) is HistoricalNativeReviewCustody,
            'ordinary_historical_review_request_custody')
    raw = _read_root_immutable(request_path, limit=8192)
    record = decode(raw, limit=8192)
    expected_bootstrap = digest({
        'native_input_sha256': digest(decode(_read_root_immutable(
            Path(request_path).parent / 'native-verified-input.json', limit=8192), limit=8192)),
        'control_proof_sha256': digest(decode(_read_root_immutable(
            Path(request_path).parent / 'control-verified-proof.json', limit=8192), limit=8192)),
    })
    require(type(record) is dict and record.keys() == {
        'schema', 'request', 'evaluation_intent_sha256', 'bootstrap_sha256'}
            and record['schema'] == 'uif.bootstrap-historical-review-request/1'
            and record['bootstrap_sha256'] == expected_bootstrap,
            'ordinary_historical_review_request_shape')
    body = dict(record['request']) if type(record['request']) is dict else None
    require(body is not None and type(body.get('reviewer')) is dict
            and type(body.get('signal')) is dict, 'ordinary_historical_review_request_shape')
    body['reviewer'] = AuthorityIdentity(**body['reviewer'])
    signal = dict(body['signal'])
    signal['fence'] = _fence(signal['fence'])
    body['signal'] = OrdinaryCompletionSignal(**signal)
    request = ReviewEvaluationRequest(**body)
    require(request.signal == custody.bootstrap.proof.signal
            and request.original_id == custody.bootstrap.review_original_id
            and request.reviewer.session_id != request.signal.fence.owner_session
            and record['evaluation_intent_sha256'] == pinned_sha(record['evaluation_intent_sha256']),
            'ordinary_historical_review_request_binding')
    return request


def prepare_historical_native_review_from_disk(*, custody, request):
    """Construct one ``NativeReviewPreparation`` from immutable cold custody.

    It is intentionally a pure reader/preparer: callers still need a separate
    durable first-review reservation and guarded UID883 launch.  In particular
    this routine cannot create a Pool record, evaluation intent, or verdict.
    """
    from .native_composition import (_clean_git_environment, _handoff_directory,
        _retained_handoff_bytes, _verify_source_checkout, workspace_recovery_digest)
    from .ordinary_review_evidence import ProtectedOrdinaryResult
    from .ordinary_review_worker import ReviewEvaluationRequest
    from .read_only_settlement import completion_digest, verified_native_result
    from ..handoff_store import decode, wire

    require(type(custody) is HistoricalNativeReviewCustody and type(request) is ReviewEvaluationRequest
            and request.signal == custody.bootstrap.proof.signal
            and request.original_id == custody.bootstrap.review_original_id,
            'ordinary_historical_review_prepare_request')
    signal, assignment, workspace = custody.bootstrap.proof.signal, custody.assignment, custody.workspace
    # Check the actual selected checkout before reading untrusted author text.
    assignment_raw = _read_root_immutable(custody.assignment_path, limit=64_000)
    assignment_record = decode(assignment_raw, limit=64_000)
    data = assignment_record['assignment']
    _verify_source_checkout(workspace, assignment.source, data['git_config_sha256'],
                            git_env=_clean_git_environment())
    settlement = workspace / '.stokowski' / 'settlement.json'
    require(settlement.is_file() and settlement.resolve(strict=True) == settlement,
            'ordinary_historical_review_prepare_settlement')
    settlement_record = decode(settlement.read_bytes(), limit=512 * 1024)
    require(type(settlement_record) is dict
            and settlement_record.get('kind') == 'worker'
            and settlement_record.get('phase') == 'report-unknown'
            and settlement_record.get('original_status') == 'succeeded'
            and settlement_record.get('report_posted') is False
            and settlement_record.get('no_write_report_suppressed') is True
            and not settlement_record.get('attempted') and not settlement_record.get('publication_event')
            and settlement_record.get('issue_id') == signal.fence.scope.key.issue_id
            and settlement_record.get('session_id') == signal.attempt_id
            and settlement_record.get('run') == signal.run
            and settlement_record.get('scope_sha256') == signal.scope_sha256,
            'ordinary_historical_review_prepare_settlement')
    original = custody.bootstrap.native_original_id
    journal = workspace / '.git' / 'uif-original-effects'
    with _handoff_directory(journal) as fd:
        signal_raw = _retained_handoff_bytes(fd, signal.claim_request_id + '.ordinary-completion-signal', 8192)
        intent_raw = _retained_handoff_bytes(fd, original + '.codex-intent', 8192)
        result_raw = _retained_handoff_bytes(fd, original + '.codex-result', 256 * 1024)
        report_name = digest({'attempt': signal.attempt_id, 'slot': '_publish_run_report',
                              'kind': 'comment', 'issue': signal.fence.scope.key.issue_id}) + '.linear'
        try:
            os.stat(report_name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise Hold('ordinary_historical_review_prepare_report')
    require(signal_raw == wire(asdict(signal))
            and sha256(intent_raw).hexdigest() == custody.bootstrap.intent_sha256
            and sha256(result_raw).hexdigest() == custody.bootstrap.result_sha256,
            'ordinary_historical_review_prepare_bytes')
    result = decode(result_raw, limit=256 * 1024)
    result_text = result.get('result_text') if type(result) is dict else None
    require(type(result_text) is str and settlement_record.get('result_text') == result_text,
            'ordinary_historical_review_prepare_result')
    intent_sha, result_sha = verified_native_result(intent_raw, result_raw, custody.original.lease.fence,
        signal.attempt_id, original, result_text)
    expected = completion_digest(fence=signal.fence, attempt_id=signal.attempt_id, run=signal.run,
        intent_sha256=intent_sha, result_sha256=result_sha, report_disposition={'kind': 'suppressed'})
    require(expected == signal.completion_sha256, 'ordinary_historical_review_prepare_completion')
    current = ProtectedOrdinaryResult(signal, original, intent_raw, result_raw, result_text, None, 'suppressed')
    return NativeReviewPreparation(request, current, signal, assignment.source,
        digest(asdict(assignment.source)), custody.original, workspace, workspace_recovery_digest(workspace))


class NativeEvidenceBroker:
    """Read current tracker/authority evidence through enrolled Native owners.

    The approval resolver is deliberately distinct from the tracker and is
    expected to return a protected policy/store observation for this exact
    hint.  A Linear state can therefore neither create eligibility nor pick a
    repository/project scope.
    """

    def __init__(self, *, composition, projects, approved_scope, observe_source=None, timeout=5):
        require(callable(approved_scope) and type(timeout) is int and 1 <= timeout <= 60,
                'ordinary_native_broker_binding')
        enabled = frozenset(projects)
        require(bool(enabled) and all(type(project) is str and bool(project) for project in enabled),
                'ordinary_native_broker_roster')
        self._composition = composition
        self._projects = enabled
        self._approved_scope = approved_scope
        self._observe_source = observe_source
        self._timeout = timeout
        self._lock = RLock()
        self._owners = {}
        # This optional reader is installed only by the enrolled Native role
        # composition.  It is not selected by a Control request and has no
        # fallback to the legacy per-candidate authority reads.
        self._raw_candidate_batch = None
        self._raw_candidate_installation = None
        self._raw_candidate_epoch = None
        # Event loops are retained only while their exact current native
        # completion is active.  They are never a second completion ledger.
        self._settlement_events = {}
        self._settlement_wake_enabled = False

    def install_raw_candidate_batch(self, reader, *, installation_sha256, coordinator_epoch):
        """Install the one Native-owned advisory batch reader exactly once."""
        require(callable(reader) and self._raw_candidate_batch is None
                and type(coordinator_epoch) is int and coordinator_epoch > 0,
                'ordinary_native_raw_candidate_batch_binding')
        installation = pinned_sha(installation_sha256)
        self._raw_candidate_batch = reader
        self._raw_candidate_installation = installation
        self._raw_candidate_epoch = coordinator_epoch

    def register_owner(self, owner):
        """Register an actual started project's existing tracker on its loop."""
        project = getattr(owner, 'project_name', None)
        require(project in self._projects and callable(getattr(owner, '_ensure_linear_client', None))
                and hasattr(owner, 'cfg') and hasattr(owner.cfg, 'tracker')
                and type(getattr(owner.cfg.tracker, 'project_slug', None)) is str,
                'ordinary_native_broker_owner')
        loop = asyncio.get_running_loop()
        with self._lock:
            prior = self._owners.get(project)
            require(prior is None or prior[0] is owner, 'ordinary_native_broker_owner_changed')
            self._owners[project] = (owner, loop)

    def _owner(self, project):
        with self._lock:
            current = self._owners.get(project)
        require(current is not None, 'ordinary_native_broker_unhydrated')
        return current

    @staticmethod
    def _settlement_key(signal):
        from .ordinary_settlement_events import _signal
        signal = _signal(signal)
        return signal.project, signal.fence.scope.key.issue_id, signal.attempt_id

    def install_settlement_wake(self):
        """Return the enrolled Native-only inlet for Control outcome wakes.

        The composition callback is intentionally synchronous and local.  It
        must independently prove the retained notice and current owner before
        this adapter can schedule the existing owner's settlement method.
        """
        require(callable(getattr(self._composition, 'validate_ordinary_completion_wake', None)),
                'ordinary_native_settlement_wake_binding')
        self._settlement_wake_enabled = True
        return self.wake_settlement

    def refill_after_settlement(self, owner):
        """Wake the registered owner's existing intake after verified release."""
        if not self._settlement_wake_enabled:
            return
        registered, loop = self._owner(owner.project_name)
        require(registered is owner and loop is asyncio.get_running_loop(),
                'ordinary_native_settlement_refill_owner')
        request = getattr(owner, '_uif_request_refill', None)
        if callable(request):
            request()

    def _settlement_candidate(self, owner, signal):
        from .ordinary_completion_recovery import NativeCompletionCandidate
        candidate = self._composition.validate_ordinary_completion_wake(owner, signal)
        require(type(candidate) is NativeCompletionCandidate and candidate.owner is owner
                and getattr(candidate.issue, 'id', None) == signal.fence.scope.key.issue_id
                and getattr(candidate.attempt, 'session_id', None) == signal.attempt_id
                and getattr(candidate.original, 'attempt_id', None) == signal.attempt_id
                and getattr(getattr(candidate.original, 'lease', None), 'fence', None) == signal.fence
                and getattr(candidate.grant, 'attempts', None) == (signal.attempt_id,),
                'ordinary_native_settlement_wake_current')
        return candidate

    def wake_settlement(self, signal):
        """Receive one authenticated Control locator without accepting it.

        This runs from the role-listener thread.  Key ownership and all event
        state changes happen on the registered Native owner loop; a changed
        signal can neither replace an active event nor create a settlement.
        """
        key = self._settlement_key(signal)
        try:
            owner, loop = self._owner(signal.project)
        except Hold:
            return False

        def enqueue():
            from .ordinary_settlement_events import (CurrentNativeSettlement,
                                                      NativeSettlementEventLoop)
            current = self._settlement_events.get(key)
            if current is not None:
                event, expected = current
                if expected != signal:
                    return
                event.wake(signal)
                return
            if len(self._settlement_events) >= _SETTLEMENT_WAKE_LIMIT:
                return

            def observe_current(expected_owner, expected_signal):
                candidate = self._settlement_candidate(expected_owner, expected_signal)
                return CurrentNativeSettlement(expected_owner, expected_signal, candidate)

            async def resolve(current_notice):
                candidate = current_notice.candidate
                require(candidate is not None, 'ordinary_native_settlement_wake_current')
                issue, attempt = candidate.issue, candidate.attempt
                existing = owner._tasks.get(issue.id)
                if existing is not None and not existing.done():
                    require(existing is not asyncio.current_task(),
                            'ordinary_native_settlement_wake_reentrant')
                    try:
                        await asyncio.shield(existing)
                    except asyncio.CancelledError:
                        raise
                    except Exception as error:
                        raise Hold('ordinary_native_settlement_wake_vendor') from error
                # Waiting for a vendor task cannot make its old owner/attempt
                # current.  Re-read the exact protected local notice first.
                refreshed = self._settlement_candidate(owner, signal)
                require(refreshed.owner is owner and refreshed.issue is issue
                        and refreshed.attempt is attempt, 'ordinary_native_settlement_wake_changed')
                incumbent = owner._tasks.get(issue.id)
                require(incumbent is None or incumbent.done(),
                        'ordinary_native_settlement_wake_vendor')
                outcome = owner._resume_settlement(issue, attempt)
                require(inspect.isawaitable(outcome), 'ordinary_native_settlement_wake_resume')
                task = loop.create_task(outcome)
                owner._tasks[issue.id] = task
                try:
                    await asyncio.shield(task)
                finally:
                    if owner._tasks.get(issue.id) is task:
                        owner._tasks.pop(issue.id, None)

            event = NativeSettlementEventLoop(loop=loop, owner=owner, signal=signal,
                observe_current=observe_current, resolve=resolve)
            self._settlement_events[key] = (event, signal)

            async def retire():
                await event.wait_idle()
                if self._settlement_events.get(key) == (event, signal):
                    self._settlement_events.pop(key, None)

            event.wake(signal)
            loop.create_task(retire())

        loop.call_soon_threadsafe(enqueue)
        return True

    def _issue(self, hint):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project in self._projects,
                'ordinary_native_broker_hint')
        owner, loop = self._owner(hint.project)

        async def fetch():
            client = owner._ensure_linear_client()
            return await client.fetch_issue(hint.issue_id, owner.cfg.tracker.project_slug)

        # The selected Native event loop is never blocked by itself. A caller
        # in that loop must use the async tracker path rather than re-enter it.
        try:
            require(asyncio.get_running_loop() is not loop, 'ordinary_native_broker_loop')
        except RuntimeError:
            pass
        future = asyncio.run_coroutine_threadsafe(fetch(), loop)
        try:
            issue = future.result(self._timeout)
        except Exception as error:
            future.cancel()
            raise Hold('ordinary_native_broker_tracker') from error
        require(issue is not None and getattr(issue, 'id', None) == hint.issue_id
                and type(getattr(issue, 'identifier', None)) is str,
                'ordinary_native_broker_tracker')
        return issue

    def _approved(self, hint, expected=None):
        approved = self._approved_scope(hint)
        require(type(approved) is ApprovedNativeScope
                and approved.scope.key.issue_id == hint.issue_id
                and pinned_sha(hint.scope_sha256) == hint.scope_sha256,
                'ordinary_native_broker_approval')
        if expected is not None:
            require((getattr(expected, 'scope', None), getattr(expected, 'source', None),
                     getattr(expected, 'installation_sha256', None),
                     getattr(expected, 'coordinator_epoch', None), getattr(expected, 'eligible', None)) ==
                    (approved.scope, approved.source, approved.installation_sha256,
                     approved.coordinator_epoch, approved.eligible),
                    'ordinary_native_broker_approval_changed')
        expected = self._composition.remote.project_scope(hint.project, hint.issue_id, approved.source)
        require(approved.scope == expected, 'ordinary_native_broker_scope')
        return approved

    def observe_native_scope(self, hint, current=None):
        """Fresh tracker read with the installed publication scope algorithm."""
        if current is None:
            approved = self._approved(hint)
        else:
            # ``current`` is the authenticated result returned by this same
            # Native owner immediately before the independent tracker read.
            # Re-read the protected approval, but do not issue a second
            # advisory project lookup for the same exact scope.  Any changed
            # approval, epoch, installation, or tracker fact still holds.
            require(type(current) is CurrentOrdinaryIssue
                    and (current.project, current.scope.key.issue_id, current.scope_sha256) ==
                    (hint.project, hint.issue_id, pinned_sha(hint.scope_sha256)),
                    'ordinary_native_broker_observation')
            approved = self._approved_scope(hint)
            require(type(approved) is ApprovedNativeScope
                    and (current.scope, current.installation_sha256,
                         current.coordinator_epoch, current.eligible) ==
                    (approved.scope, approved.installation_sha256,
                     approved.coordinator_epoch, approved.eligible),
                    'ordinary_native_broker_observation_changed')
        issue = self._issue(hint)
        from stokowski.publication import scope as publication_scope
        observed = pinned_sha(publication_scope(issue))
        require(observed == hint.scope_sha256
                and (current is None or issue.identifier == current.issue_identifier),
                'ordinary_native_broker_scope_changed')
        return {'issue_id': issue.id, 'identifier': issue.identifier, 'scope_sha256': observed}

    def observe_authority_issue(self, hint, expected=None):
        """Fresh exact claim disposition, coupled to separate approved scope."""
        approved = self._approved(hint, expected)
        issue = self._issue(hint)
        from stokowski.publication import scope as publication_scope
        observed = pinned_sha(publication_scope(issue))
        require(observed == hint.scope_sha256, 'ordinary_native_broker_scope_changed')
        claim = self._composition.remote.read_claim(hint.project, hint.issue_id, False)
        if claim is None:
            disposition = 'claim_absent'
        else:
            require(claim.project == hint.project and claim.lease.fence.scope == approved.scope,
                    'ordinary_native_broker_claim_changed')
            disposition = 'claim_present'
        return CurrentOrdinaryIssue(hint.project, approved.scope, issue.identifier, observed,
                                    approved.eligible, disposition,
                                    approved.coordinator_epoch, approved.installation_sha256)

    def observe_source(self, source):
        """Return separately pinned source/bundle evidence from Native custody."""
        require(type(source) is SourcePin and callable(self._observe_source),
                'ordinary_native_broker_source_unavailable')
        observed = self._observe_source(source)
        require(type(observed) is CurrentOrdinarySource and observed.source == source,
                'ordinary_native_broker_source_changed')
        return observed

    def _raw_candidate_tracker(self, hint):
        """Run the existing tracker and local ownership checks."""
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project in self._projects,
                'ordinary_native_raw_candidate')
        owner, loop = self._owner(hint.project)

        async def observe():
            from stokowski.orchestrator import state_key
            from stokowski.publication import scope as publication_scope

            issue = await owner._ensure_linear_client().fetch_issue(
                hint.issue_id, owner.cfg.tracker.project_slug)
            require(issue is not None and issue.id == hint.issue_id
                    and type(getattr(issue, 'identifier', None)) is str
                    and pinned_sha(publication_scope(issue)) == hint.scope_sha256,
                    'ordinary_native_raw_candidate_tracker')
            candidate = getattr(owner, '_uif_fresh_ordinary_candidate', None)
            require(state_key(issue.state) in {'todo', 'ready'}
                    and callable(candidate) and candidate(issue) is True
                    and issue.id not in owner.running and issue.id not in owner.claimed
                    and issue.id not in owner.completed and issue.id not in owner._pending_gates
                    and issue.id not in owner.retry_attempts and issue.id not in owner._input_hold_repairs
                    and issue.id not in getattr(owner, '_terminal_observed', {})
                    and (issue.id not in owner._tasks or owner._tasks[issue.id].done())
                    and all(getattr(blocker, 'state', None) and
                            state_key(blocker.state) in {state_key(name) for name in owner.cfg.terminal_linear_states()}
                            for blocker in getattr(issue, 'blocked_by', ())),
                    'ordinary_native_raw_candidate_ineligible')
            return issue

        try:
            require(asyncio.get_running_loop() is not loop, 'ordinary_native_broker_loop')
        except RuntimeError:
            pass
        future = asyncio.run_coroutine_threadsafe(observe(), loop)
        try:
            return future.result(self._timeout)
        except Exception as error:
            future.cancel()
            raise Hold(_raw_candidate_tracker_hold(error)) from error

    def observe_raw_ordinary_candidates(self, expectations):
        """Observe at most sixteen raw candidates through one advisory read.

        Each local source/tracker failure is held independently.  The one
        authority read is all-or-hold for the remaining exact slice, and is
        never used as a grant, claim, or effect fence.
        """
        from .ordinary_candidate_authority_batch import (RawOrdinaryCandidateDisposition,
                                                         RawOrdinaryCandidateExpectation)
        from .ordinary_native_evidence_transport import RawOrdinaryCandidateResult
        require(type(expectations) is tuple and 0 < len(expectations) <= 16
                and all(type(item) is RawOrdinaryCandidateExpectation for item in expectations),
                'ordinary_native_raw_candidate_batch')
        seen = set()
        for item in expectations:
            key = (item.hint.project, item.hint.issue_id)
            require(key not in seen, 'ordinary_native_raw_candidate_batch_duplicate')
            seen.add(key)
        reader = self._raw_candidate_batch
        if reader is None:
            return tuple(RawOrdinaryCandidateResult(item, None,
                'ordinary_native_raw_candidate_batch_unavailable') for item in expectations)

        local = {}
        result = {}
        source_checks = {}
        for item in expectations:
            try:
                require(item.hint.project in self._projects, 'ordinary_native_raw_candidate')
                if item.source not in source_checks:
                    source_checks[item.source] = False
                    observation = self.observe_source(item.source)
                    source_checks[item.source] = observation.current_develop == item.source.base
                require(source_checks[item.source], 'ordinary_native_raw_candidate_source')
            except (Hold, OSError, RuntimeError, TypeError, ValueError):
                result[item] = RawOrdinaryCandidateResult(item, None,
                    'ordinary_native_raw_candidate_local_hold')
                continue
            try:
                local[item] = self._raw_candidate_tracker(item.hint)
            except (Hold, OSError, RuntimeError, TypeError, ValueError) as error:
                result[item] = RawOrdinaryCandidateResult(item, None,
                    _raw_candidate_tracker_hold(error))
        selected = tuple(item for item in expectations if item in local)
        if selected:
            try:
                installation = self._composition.installation()
                require(installation['coordinator_epoch'] == self._raw_candidate_epoch,
                        'ordinary_native_raw_candidate_batch_epoch')
                # Join the same opt-in circuit used by the retained singleton
                # observer. During normal operation this performs exactly the
                # one batch read. After a typed 503 cooldown, RemoteAuthority
                # performs and validates one recovery status before reopening
                # this batch request; it never reuses a cached authority fact.
                with self._composition.remote.advisory_observation() as recovery_status:
                    if recovery_status is not None:
                        require(not recovery_status['stopped']
                                and recovery_status['coordinator_epoch'] == self._raw_candidate_epoch
                                and recovery_status.get('installation_sha256') ==
                                self._raw_candidate_installation,
                                'ordinary_native_raw_candidate_batch_recovery')
                    observed = reader(selected)
                require(type(observed) is tuple and len(observed) == len(selected),
                        'ordinary_native_raw_candidate_batch_reply')
                for expected, advisory in zip(selected, observed, strict=True):
                    require(type(advisory) is RawOrdinaryCandidateDisposition
                            and advisory.expectation == expected,
                            'ordinary_native_raw_candidate_batch_reply')
                    issue = local[expected]
                    require(advisory.scope.key.issue_id == expected.hint.issue_id,
                            'ordinary_native_raw_candidate_scope')
                    if expected.hint.project == 'OffMenu':
                        binding = Scope(self._composition.remote.repository_id,
                            LinearKey(self._composition.remote.workspace_id,
                                      self._composition.remote.project_id,
                                      expected.hint.issue_id))
                        require(advisory.scope == binding,
                                'ordinary_native_raw_candidate_scope')
                    if advisory.disposition == 'unclaimed':
                        result[expected] = RawOrdinaryCandidateResult(expected,
                            CurrentOrdinaryIssue(expected.hint.project, advisory.scope, issue.identifier,
                                expected.hint.scope_sha256, True, 'claim_absent',
                                self._raw_candidate_epoch, self._raw_candidate_installation), None)
                    else:
                        result[expected] = RawOrdinaryCandidateResult(expected, None,
                            'ordinary_native_raw_candidate_claim_held')
            except (Hold, OSError, RuntimeError, TypeError, ValueError):
                for item in selected:
                    result[item] = RawOrdinaryCandidateResult(item, None,
                        'ordinary_native_raw_candidate_batch_hold')
        return tuple(result[item] for item in expectations)

    def observe_raw_ordinary_candidate(self, hint, source):
        """Observe a fresh, unclaimed ordinary candidate without approving it.

        This is deliberately narrower than the admission reader: the source
        pin is supplied by the authenticated Control caller, no standing
        policy is consulted, and no claim/grant/effect is created.
        """
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project in self._projects,
                'ordinary_native_raw_candidate')
        observed_source = self.observe_source(source)
        require(observed_source.current_develop == source.base,
                'ordinary_native_raw_candidate_source')
        issue = self._raw_candidate_tracker(hint)
        installation = self._composition.installation()
        # Like the paired batch path, this scope may coalesce a 503. It can
        # only observe fresh authority facts.
        with self._composition.remote.advisory_observation() as recovered_status:
            status = recovered_status if recovered_status is not None else self._composition.remote.status()
            require(not status['stopped'] and status['coordinator_epoch'] == installation['coordinator_epoch']
                    and type(status.get('installation_sha256')) is str,
                    'ordinary_native_raw_candidate_authority')
            installation_sha256 = pinned_sha(status['installation_sha256'])
            scope = self._composition.remote.project_scope(hint.project, hint.issue_id, source)
            require(scope.key.issue_id == hint.issue_id and pinned_sha(hint.scope_sha256) == hint.scope_sha256,
                    'ordinary_native_raw_candidate_scope')
            claim = self._composition.remote.read_claim(hint.project, hint.issue_id, False)
            require(claim is None, 'ordinary_native_raw_candidate_claim')
            return CurrentOrdinaryIssue(hint.project, scope, issue.identifier, hint.scope_sha256, True,
                                        'claim_absent', status['coordinator_epoch'], installation_sha256)


def bind_live_native_completion_source(*, native_uid, projects, composition):
    """Return the selected Native process's bounded current-result reader.

    A candidate listener can be assembled beside the predecessor before its
    normal Native composition has been hydrated. That is a hold, rather than
    evidence that the live process has no unresolved completions. Once the
    selected normal launcher supplies its composition, the composition itself
    supplies only its live, lock-protected references.
    """
    require(type(native_uid) is int and native_uid > 0, 'ordinary_native_source_role')

    def read_current(limit, cursor=None):
        require(os.geteuid() == native_uid, 'ordinary_native_source_role')
        current = getattr(composition, 'read_current_ordinary_completion', None)
        if not callable(current):
            return CompletionRecoveryPage((), held=1)
        try:
            return current(limit, cursor)
        except (Hold, OSError):
            return CompletionRecoveryPage((), held=1)

    # The in-process page is private object custody. The role socket receives
    # only independently revalidated public signals from the existing reader.
    return bind_native_completion_recovery_source(native_uid=native_uid, projects=projects,
                                                   composition=composition,
                                                   read_current=read_current)


def resolve_current_ordinary_result(*, composition, signal):
    """Read an exact protected result from current Native custody only.

    ``None`` means the requested signal is not currently hydrated or could not
    be revalidated. It is never a substitute verdict or reconstructed result.
    """
    resolve = getattr(composition, 'resolve_current_ordinary_result', None)
    if not callable(resolve):
        return None
    try:
        return resolve(signal)
    except (Hold, OSError):
        return None
