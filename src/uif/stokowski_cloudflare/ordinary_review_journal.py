"""Private same-original verdict record under a distinct enrolled reviewer."""
from dataclasses import asdict, dataclass
import os
from pathlib import Path
import stat

from ..effect_authority import AuthorityIdentity, ClaimFence, Operation, pinned_sha
from ..handoff_store import Hold, decode, digest, require, wire
from ..quota_handoff import token
from .native_composition import OrdinaryCompletionSignal, _retain_handoff_original
from .ordinary_review_evidence import AuthenticatedOrdinaryReview, ProtectedOrdinaryResult
from .read_only_settlement import completion_digest, verified_native_result

_SCHEMA = 'uif.ordinary-review-verdict/1'
_LIMIT = 16_384


@dataclass(frozen=True)
class ReviewCustody:
    """Independently commissioned install record; never caller input."""

    directory: Path
    reviewer: AuthorityIdentity
    reviewer_uid: int
    native_uid: int

    def __post_init__(self):
        require(isinstance(self.directory, Path) and self.directory.is_absolute()
                and self.directory != Path('/') and '..' not in self.directory.parts
                and type(self.reviewer) is AuthorityIdentity
                and all(type(n) is int and 0 <= n < 2**32-1 for n in
                        (self.reviewer_uid, self.native_uid))
                and self.reviewer_uid != self.native_uid, 'ordinary_review_custody_identity')


def _same_realm(custody, signal):
    require(type(custody) is ReviewCustody and type(signal) is OrdinaryCompletionSignal
            and type(signal.fence) is ClaimFence, 'ordinary_review_custody_identity')
    authority = custody.reviewer
    fence = signal.fence
    require((authority.authority_id, authority.deployment_sha256, authority.policy_sha256) ==
                (fence.authority_id, fence.deployment_sha256, fence.policy_sha256)
            and authority.session_id != fence.owner_session,
            'ordinary_review_custody_independence')


def _name(signal):
    return digest({'schema':_SCHEMA,'signal':asdict(signal)}) + '.ordinary-review'


def _directory(custody):
    # Control may read the non-writable private reviewer record through its
    # existing privileged runtime, without changing ownership or file modes.
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in custody.directory.parts[1:]:
            child = os.open(part, os.O_DIRECTORY | os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            require(info.st_uid in (0,custody.reviewer_uid) and not info.st_mode & 0o022,
                    'ordinary_review_custody_directory')
        info = os.fstat(fd)
        require(info.st_uid == custody.reviewer_uid and stat.S_IMODE(info.st_mode)==0o700,
                'ordinary_review_custody_directory')
        result, fd = fd, None
        return result
    finally:
        if fd is not None:
            os.close(fd)


def verified_review_verdict(custody, current, *, verdict):
    """Derive exact result pins without writing anything or conducting a review."""
    require(type(current) is ProtectedOrdinaryResult and type(verdict) is bool,
            'ordinary_review_custody_verdict')
    signal = current.retained_signal
    _same_realm(custody, signal)
    native_id = token(current.native_original_id)
    require(native_id == digest({'kind':'uif.native-codex-turn/1',
                'issue_id':signal.fence.scope.key.issue_id, 'attempt_id':signal.attempt_id}),
            'ordinary_review_custody_original')
    intent, result = verified_native_result(current.intent_raw, current.result_raw, signal.fence,
        signal.attempt_id, native_id, current.result_text)
    operation = current.report_operation
    if operation is None and current.report_disposition == 'suppressed':
        report = {'kind':'suppressed'}
    else:
        require(type(operation) is Operation and operation.fence == signal.fence
                and current.report_disposition == 'exact-original-absent'
                and operation.original_id == digest({'attempt':signal.attempt_id,
                    'issue':signal.fence.scope.key.issue_id, 'slot':'_publish_run_report', 'kind':'comment'}),
                'ordinary_review_custody_report')
        report = {'kind':'exact-original-absent','operation_sha256':digest(asdict(operation))}
    require(completion_digest(fence=signal.fence, attempt_id=signal.attempt_id, run=signal.run,
        intent_sha256=intent, result_sha256=result, report_disposition=report) ==
            signal.completion_sha256, 'ordinary_review_custody_original')
    return AuthenticatedOrdinaryReview(custody.reviewer, signal, native_id,
                                       intent, result, digest(report), verdict)


def retain_review_verdict(custody, current, *, verdict):
    """Called by the actual independent reviewer after deciding the result."""
    approval = verified_review_verdict(custody, current, verdict=verdict)
    require(os.geteuid() == custody.reviewer_uid, 'ordinary_review_custody_writer')
    signal = approval.signal
    fd = _directory(custody)
    try:
        _retain_handoff_original(custody.directory, _name(signal),
                                 wire({'schema':_SCHEMA, 'verdict':asdict(approval)}), _LIMIT)
        target = custody.directory.stat(follow_symlinks=False)
        checked = os.fstat(fd)
        require((target.st_dev,target.st_ino)==(checked.st_dev,checked.st_ino),
                'ordinary_review_custody_directory')
    finally:
        os.close(fd)
    return approval


def observe_review_verdict(custody, signal):
    """Exact no-write read. Absent stays absent, verified negative stays negative."""
    _same_realm(custody, signal)
    fd = _directory(custody)
    try:
        try:
            handle = os.open(_name(signal), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
        except FileNotFoundError:
            return None
        with os.fdopen(handle, 'rb') as stream:
            initial = os.fstat(stream.fileno())
            require(stat.S_ISREG(initial.st_mode) and initial.st_nlink==1
                    and initial.st_uid==custody.reviewer_uid
                    and stat.S_IMODE(initial.st_mode)==0o600 and 0<initial.st_size<=_LIMIT,
                    'ordinary_review_custody_verdict')
            raw = stream.read(_LIMIT+1)
            final = os.fstat(stream.fileno())
            require((len(raw),final.st_mtime_ns,final.st_ctime_ns)==
                    (initial.st_size,initial.st_mtime_ns,initial.st_ctime_ns),
                    'ordinary_review_custody_verdict')
    finally:
        os.close(fd)
    record = decode(raw, limit=_LIMIT)
    require(type(record) is dict and record.keys()=={'schema','verdict'}
            and record['schema']==_SCHEMA and wire(record)==raw,
            'ordinary_review_custody_verdict')
    fields = record['verdict']
    require(type(fields) is dict and fields.keys()=={
                'reviewer','signal','native_original_id','intent_sha256','result_sha256','report_sha256','accepted'}
            and fields['reviewer']==asdict(custody.reviewer) and fields['signal']==asdict(signal)
            and type(fields['accepted']) is bool, 'ordinary_review_custody_verdict')
    return AuthenticatedOrdinaryReview(custody.reviewer, signal, token(fields['native_original_id']),
        pinned_sha(fields['intent_sha256']), pinned_sha(fields['result_sha256']),
        pinned_sha(fields['report_sha256']), fields['accepted'])
