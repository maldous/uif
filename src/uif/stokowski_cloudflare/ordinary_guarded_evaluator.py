"""No-write adapter for the existing guarded host reviewer runner."""
from dataclasses import asdict, dataclass, fields
import os
from pathlib import Path

from ..effect_authority import pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import token
from .native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .ordinary_review_evidence import ProtectedOrdinaryResult
from .ordinary_review_journal import ReviewCustody, verified_review_verdict
from .ordinary_review_worker import ReviewEvaluationReceipt, ReviewEvaluationRequest

_MODE = 'read-only'
_PROFILE_SCHEMA = 'uif.ordinary-guarded-evaluator/1'
_PROFILE_MEMBER = 'ordinary-no-write-profile.json'
_PROFILE_LIMIT = 16_384


def _absolute(raw):
    require(type(raw) is str and Path(raw).is_absolute() and Path(raw) != Path('/')
            and '..' not in Path(raw).parts and Path(raw).as_posix()==raw,
            'ordinary_guarded_evaluator_path')
    return Path(raw)


@dataclass(frozen=True)
class GuardedEvaluatorProfile:
    """Accepted interpretation of the existing isolated review-role record."""

    reviewer_uid: int
    guard_sha256: str
    dropper_sha256: str
    runtime_sha256: str
    runner_provenance_sha256: str
    role_policy_sha256: str
    workspace_root: str
    attempt_root: str
    model: str
    effort: str

    def __post_init__(self):
        require(type(self.reviewer_uid) is int and 0 < self.reviewer_uid < 2**32-1,
                'ordinary_guarded_evaluator_principal')
        for value in (self.guard_sha256,self.dropper_sha256,self.runtime_sha256,
                      self.runner_provenance_sha256,self.role_policy_sha256):
            pinned_sha(value)
        _absolute(self.workspace_root)
        _absolute(self.attempt_root)
        token(self.model)
        token(self.effort)

    def fingerprint(self):
        return digest({'schema': _PROFILE_SCHEMA, **asdict(self)})


def read_registered_guarded_profile(custody, expected_sha256):
    """Read the already approved no-write profile under the enrolled reviewer.

    The expected fingerprint comes from protected commissioning, not from the
    profile itself, a notification, or the historical written-report launcher.
    """
    require(type(custody) is ReviewCustody and os.geteuid() == custody.reviewer_uid,
            'ordinary_guarded_evaluator_profile_custody')
    pin = pinned_sha(expected_sha256)
    with _handoff_directory(custody.directory) as fd:
        raw = _retained_handoff_bytes(fd, _PROFILE_MEMBER, _PROFILE_LIMIT)
    return _decode_guarded_profile(raw, custody.reviewer_uid, pin)


def verify_registered_guarded_runner(custody, profile_sha256, *, host_runner):
    """Read back the enrolled runner's actual read-only provenance without a run.

    The caller supplies the installed runner object from its existing role
    runtime. This confirms its profile pin, not a verdict or callable receipt
    observer, and does not prepare, submit or observe any evaluation.
    """
    profile = read_registered_guarded_profile(custody, profile_sha256)
    provenance = getattr(host_runner, 'provenance', None)
    require(callable(provenance), 'ordinary_guarded_evaluator_runner')
    actual = digest(provenance(_MODE))
    require(actual == profile.runner_provenance_sha256,
            'ordinary_guarded_evaluator_runner')
    return {'profile_sha256': profile.fingerprint(),
            'runner_provenance_sha256': actual,
            'status': 'runner_verified_not_evaluated'}


def _decode_guarded_profile(raw, reviewer_uid, pin):
    data = decode(raw, limit=_PROFILE_LIMIT)
    require(type(data) is dict and data.keys() == {
        'schema', *(field.name for field in fields(GuardedEvaluatorProfile))
    } and data['schema'] == _PROFILE_SCHEMA and raw == wire(data),
            'ordinary_guarded_evaluator_profile_shape')
    profile = GuardedEvaluatorProfile(**{k: v for k, v in data.items() if k != 'schema'})
    require(profile.reviewer_uid == reviewer_uid and profile.fingerprint() == pin,
            'ordinary_guarded_evaluator_profile_pin')
    return profile


def register_guarded_profile(custody, raw, *, expected_sha256):
    """Publish exact reviewed bytes once; no evaluator, provider or role changes.

    A protected maintenance invocation supplies the existing custody and an
    independently approved pin. An identical retry reconciles the same record.
    """
    require(type(custody) is ReviewCustody
            and os.getuid() == os.geteuid() == custody.reviewer_uid,
            'ordinary_guarded_evaluator_profile_custody')
    require(type(raw) is bytes and 0 < len(raw) <= _PROFILE_LIMIT,
            'ordinary_guarded_evaluator_profile_shape')
    pin = pinned_sha(expected_sha256)
    _decode_guarded_profile(raw, custody.reviewer_uid, pin)
    with _handoff_directory(custody.directory) as fd:
        try:
            _publish_private_original(fd, _PROFILE_MEMBER, raw, prefix='.ordinary-review-profile-')
        except FileExistsError:
            pass
        require(_retained_handoff_bytes(fd, _PROFILE_MEMBER, _PROFILE_LIMIT) == raw,
                'ordinary_guarded_evaluator_profile_changed')
    return {'profile_sha256': pin, 'status': 'registered_not_evaluated'}


@dataclass(frozen=True)
class PreparedGuardedEvaluation:
    """Return only from the enrolled guard's exact per-attempt preparation."""

    evaluation: ReviewEvaluationRequest
    reviewer_uid: int
    guard_sha256: str
    dropper_sha256: str
    runtime_sha256: str
    role_policy_sha256: str
    workspace: str
    directory: str
    runner_request: dict
    runner_request_sha256: str


def bind_guarded_evaluator(*, custody, profile, host_runner, prepare_guarded, observe_guarded,
                            stop, resource_check, validate_prepared_scope=None):
    """Return the worker's submit/observe ports; reuse guard, runner and capacity.

    prepare_guarded is the existing installed role owner's preparation adapter
    and must return values from its protected launch record. observe_guarded
    must authenticate the same runner receipt independently, not interpret an
    exit code or an untrusted callback. Neither operation widens permissions.
    """
    require(type(custody) is ReviewCustody and type(profile) is GuardedEvaluatorProfile
            and custody.reviewer_uid==profile.reviewer_uid
            and all(callable(p) for p in (getattr(host_runner,'run',None),
                getattr(host_runner,'provenance',None), prepare_guarded, observe_guarded, stop, resource_check)),
            'ordinary_guarded_evaluator_binding')
    require(validate_prepared_scope is None or callable(validate_prepared_scope),
            'ordinary_guarded_evaluator_binding')
    pin=profile.fingerprint()

    def verified_request(request):
        require(type(request) is ReviewEvaluationRequest and request.evaluator_profile_sha256==pin
                and request.reviewer==custody.reviewer and os.geteuid()==profile.reviewer_uid,
                'ordinary_guarded_evaluator_binding')

    def observe(request):
        verified_request(request)
        receipt=observe_guarded(request)
        require(receipt is None or type(receipt) is ReviewEvaluationReceipt and receipt.request==request,
                'ordinary_guarded_evaluator_receipt')
        return receipt

    def submit(request, current):
        verified_request(request)
        require(type(current) is ProtectedOrdinaryResult and current.retained_signal==request.signal,
                'ordinary_guarded_evaluator_original')
        pins=asdict(verified_review_verdict(custody,current,verdict=False))
        del pins['accepted']
        require(digest(pins)==request.evidence_sha256, 'ordinary_guarded_evaluator_original')
        require(digest(host_runner.provenance(_MODE))==profile.runner_provenance_sha256,
                'ordinary_guarded_evaluator_runner')
        prepared=prepare_guarded(request,current)
        require(type(prepared) is PreparedGuardedEvaluation and prepared.evaluation==request
                and (prepared.reviewer_uid,prepared.guard_sha256,prepared.dropper_sha256,
                     prepared.runtime_sha256,prepared.role_policy_sha256)==
                    (profile.reviewer_uid,profile.guard_sha256,profile.dropper_sha256,
                     profile.runtime_sha256,profile.role_policy_sha256)
                and type(prepared.runner_request) is dict
                and digest(prepared.runner_request)==pinned_sha(prepared.runner_request_sha256),
                'ordinary_guarded_evaluator_preimage')
        workspace,directory=_absolute(prepared.workspace),_absolute(prepared.directory)
        roots = (workspace.is_relative_to(_absolute(profile.workspace_root))
                 and directory.is_relative_to(_absolute(profile.attempt_root)))
        require(roots, 'ordinary_guarded_evaluator_path')
        if validate_prepared_scope is None:
            try:
                verified = workspace.resolve(strict=True) == workspace and directory.resolve(strict=True) == directory
            except FileNotFoundError:
                verified = False
        else:
            verified = validate_prepared_scope(request, prepared) is True
        require(verified,
                'ordinary_guarded_evaluator_path')
        # Do not interpret this return as a verdict; observe only in owner custody.
        host_runner.run(workspace=workspace,directory=directory,request=prepared.runner_request,
                        mode=_MODE,stop=stop,resource_check=resource_check,model=profile.model,effort=profile.effort)
        return observe(request)

    return submit,observe


def bind_guarded_ordinary_review_worker(*, custody, profile, host_runner, prepare_guarded,
                                          observe_guarded, resolve_current, stop, resource_check):
    """Exact role entry point for the new no-write profile, not the historical worker."""
    from .ordinary_review_worker import bind_ordinary_review_worker

    submit,observe=bind_guarded_evaluator(custody=custody,profile=profile,host_runner=host_runner,
        prepare_guarded=prepare_guarded,observe_guarded=observe_guarded,stop=stop,resource_check=resource_check)
    return bind_ordinary_review_worker(custody=custody,evaluator_profile_sha256=profile.fingerprint(),
        resolve_current=resolve_current,submit_evaluation=submit,observe_evaluation=observe)



def bind_registered_guarded_review_worker(*, custody, profile_sha256, host_runner,
                                          prepare_guarded, observe_guarded,
                                          resolve_current, stop, resource_check):
    """Owner entry point that consumes the pinned role profile without writing it."""
    profile = read_registered_guarded_profile(custody, profile_sha256)
    return bind_guarded_ordinary_review_worker(
        custody=custody, profile=profile, host_runner=host_runner,
        prepare_guarded=prepare_guarded, observe_guarded=observe_guarded,
        resolve_current=resolve_current, stop=stop, resource_check=resource_check)
