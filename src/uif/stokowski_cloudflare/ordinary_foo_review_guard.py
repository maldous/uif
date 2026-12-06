"""Read the historical protected role-launch records for a Foo review run.

This is intentionally a record adapter, not the old ``ReviewLauncher``:
that launcher qualifies ``final-message.txt`` and is therefore unsuitable for
an independent decision.  The controller slot, terminal record, and returned
manifest are the only borrowed historical interfaces used here.
"""

from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
import stat
import subprocess

from ..effect_authority import pinned_sha
from ..handoff_store import Hold, decode, digest, require, wire
from ..quota_handoff import token
from .ordinary_evaluator_finalizer import GuardedNoWriteExit, GuardedNoWriteLaunch
from .ordinary_guarded_stock_child import NATIVE_REVIEW_EVENT, check_native_report
from .ordinary_reviewer_decision import GuardedProjectionObservation, read_guarded_review_decision
from .ordinary_review_worker import ReviewEvaluationRequest

_LIMIT = 256 * 1024
_SCHEMA = 'uif.foo-stock-review-guard/1'
_HELPER_SCHEMA = 'uif-role-launch/1'


def _path(value, reason):
    require(type(value) is str and Path(value).is_absolute() and value != '/'
            and '..' not in Path(value).parts, reason)
    return Path(value)


def _private(path):
    """Read an enrolled reviewer-owned regular record without following links."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                and info.st_nlink == 1 and not info.st_mode & 0o077,
                'ordinary_foo_review_guard_record_custody')
        raw = os.read(fd, _LIMIT + 1)
    finally:
        os.close(fd)
    require(0 < len(raw) <= _LIMIT, 'ordinary_foo_review_guard_record_size')
    return raw


@dataclass(frozen=True)
class FixedReviewGuard:
    """The installed read-only guard record roots and independently pinned code."""

    controller_root: Path
    role_policy_sha256: str
    guard_sha256: str
    dropper_sha256: str
    runtime_sha256: str
    runner_provenance: dict

    def __post_init__(self):
        require(isinstance(self.controller_root, Path) and self.controller_root.is_absolute()
                and self.controller_root != Path('/') and '..' not in self.controller_root.parts
                and type(self.runner_provenance) is dict, 'ordinary_foo_review_guard_binding')
        for value in (self.role_policy_sha256, self.guard_sha256, self.dropper_sha256,
                      self.runtime_sha256):
            pinned_sha(value)

    def provenance(self, mode):
        require(mode == 'read-only', 'ordinary_foo_review_guard_mode')
        return self.runner_provenance

    def projection(self, request, runner_request):
        """Read one exact clean role-broker observation and returned manifest.

        ``runner_request`` was sealed by ``prepare_role_launch`` and its digest
        is checked by ``ordinary_guarded_evaluator`` before this reader can see
        it.  It names no executable and has no verdict field.
        """
        require(type(request) is ReviewEvaluationRequest and type(runner_request) is dict
                and set(runner_request) == {
                    'schema', 'slot', 'launch_sha256', 'lease_id', 'terminal_path',
                    'manifest_path', 'projection_sha256', 'evaluator_session'},
                'ordinary_foo_review_guard_request')
        require(runner_request['schema'] == _SCHEMA, 'ordinary_foo_review_guard_request')
        slot = token(runner_request['slot'])
        launch_path = self.controller_root / slot / 'launch.json'
        terminal_path = _path(runner_request['terminal_path'], 'ordinary_foo_review_guard_request')
        manifest_path = _path(runner_request['manifest_path'], 'ordinary_foo_review_guard_request')
        require(launch_path.is_relative_to(self.controller_root)
                and terminal_path.is_relative_to(self.controller_root)
                and manifest_path.is_relative_to(self.controller_root),
                'ordinary_foo_review_guard_request')
        launch_raw, terminal_raw, manifest_raw = map(_private, (launch_path, terminal_path, manifest_path))
        launch, terminal, manifest = (decode(value, limit=_LIMIT) for value in
                                      (launch_raw, terminal_raw, manifest_raw))
        require(launch_raw == wire(launch) and terminal_raw == wire(terminal)
                and manifest_raw == wire(manifest)
                and digest(launch) == pinned_sha(runner_request['launch_sha256'])
                and launch.get('slot') == slot and launch.get('policy_sha256') == self.role_policy_sha256
                and terminal.get('request') == runner_request['launch_sha256']
                and terminal.get('state') == 'exited-clean'
                and terminal.get('output_sha256') == digest(manifest)
                and manifest.get('workspace_sha256') == runner_request['projection_sha256'],
                'ordinary_foo_review_guard_projection')
        for artifact in manifest.get('artifacts', {}).values():
            pinned_sha(artifact)
        launch_view = GuardedNoWriteLaunch(request, runner_request['launch_sha256'],
                                           token(runner_request['lease_id']), self.role_policy_sha256)
        stopped = GuardedNoWriteExit(
            runner_request['launch_sha256'], runner_request['lease_id'], self.role_policy_sha256,
            'read-only', 'exited-clean', True, True, token(runner_request['evaluator_session']),
            digest(terminal), digest(manifest), True)
        return GuardedProjectionObservation(
            launch_view, stopped, runner_request['projection_sha256'],
            runner_request['projection_sha256'], manifest_raw, launch_raw, terminal_raw)


@dataclass(frozen=True)
class TypedRoleHelper:
    """Controller-only client for Foo's installed root role-helper contract.

    The helper itself checks root policy, ``SUDO_UID``, the controller record,
    cgroup cleanup, and the exact role slot.  A reviewer cannot invoke it:
    allowing UID 883 to start, cancel, or observe another controller slot
    would defeat the installed principal split.
    """

    path: Path
    sha256: str
    controller_uid: int

    def __post_init__(self):
        require(isinstance(self.path, Path) and self.path.is_absolute()
                and self.path != Path('/') and type(self.controller_uid) is int
                and self.controller_uid > 0, 'ordinary_foo_review_guard_helper')
        pinned_sha(self.sha256)

    def call(self, action, slot):
        require(action in {'start', 'observe', 'cancel'} and type(slot) is str
                and len(slot) == 64 and all(char in '0123456789abcdef' for char in slot)
                and os.getuid() == os.geteuid() == self.controller_uid,
                'ordinary_foo_review_guard_helper_principal')
        info = self.path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                and not info.st_mode & 0o022 and sha256(self.path.read_bytes()).hexdigest() == self.sha256,
                'ordinary_foo_review_guard_helper_pin')
        completed = subprocess.run(
            ['/usr/bin/sudo', '-n', '--', str(self.path), action, slot],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            close_fds=True, timeout=12, check=True,
            env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'})
        reply = decode(completed.stdout, limit=32 * 1024 if action == 'observe' else 16_384)
        require(reply.get('schema') == _HELPER_SCHEMA and reply.get('request_sha256')
                and reply.get('state') in {'absent', 'prepared', 'running', 'exited-clean',
                                           'refused-before-fork', 'uncertain'},
                'ordinary_foo_review_guard_helper_reply')
        require(completed.stdout == wire(reply) + b'\n', 'ordinary_foo_review_guard_helper_reply')
        return reply


def _observe_typed_proof(helper, slot, launch_sha256, reply):
    """Join helper custody, its terminal record and the exact returned artifact."""
    if reply is None:
        reply = helper.call('observe', slot)
    require(reply['request_sha256'] == launch_sha256, 'ordinary_foo_review_guard_original')
    if 'ordinary_proof' not in reply:
        return None
    proof = reply['ordinary_proof']
    require(reply['state'] == 'exited-clean' and type(reply.get('exit_code')) is int
            and reply['exit_code'] == 0 and type(proof) is dict
            and proof.keys() == {'launch', 'terminal', 'manifest', 'event'},
            'ordinary_foo_review_guard_proof')
    registered, terminal, manifest, event = (proof[key] for key in ('launch', 'terminal', 'manifest', 'event'))
    require(all(type(record) is dict for record in (registered, terminal, manifest, event)),
            'ordinary_foo_review_guard_proof')
    artifacts = manifest.get('artifacts')
    projection = pinned_sha(registered.get('projection_sha256'))
    require(registered.get('slot') == slot
            and terminal.get('request') == launch_sha256 and terminal.get('state') == 'exited-clean'
            and type(terminal.get('exit_code')) is int and terminal['exit_code'] == 0
            and digest(terminal) == reply.get('receipt_sha256')
            and digest(manifest) == terminal.get('output_sha256') == reply.get('output_sha256')
            and manifest.get('workspace_sha256') == projection and type(artifacts) is dict
            and artifacts.get('decision-event.json') == digest(event) and type(event.get('thread_id')) is str,
            'ordinary_foo_review_guard_proof')
    return registered, terminal, manifest, event, projection


def _observe_typed_review(helper, *, evaluation, slot, launch_sha256, lease_id, role_policy_sha256, reply=None):
    require(type(helper) is TypedRoleHelper and type(evaluation) is ReviewEvaluationRequest,
            'ordinary_foo_review_guard_observer')
    launch = GuardedNoWriteLaunch(evaluation, launch_sha256, lease_id, role_policy_sha256)
    proof = _observe_typed_proof(helper, slot, launch.launch_sha256, reply)
    if proof is None:
        return None
    registered, terminal, manifest, event, projection = proof
    stopped = GuardedNoWriteExit(launch.launch_sha256, launch.lease_id, launch.role_policy_sha256,
        'read-only', 'exited-clean', True, True, token(event['thread_id']), digest(terminal), digest(manifest), True)
    observation = GuardedProjectionObservation(launch, stopped, projection, projection, wire(manifest),
                                              wire(registered), wire(terminal), wire(event))
    return observation


def observe_typed_review(helper, **original):
    """Keep the legacy authenticated Boolean decision interface."""
    observation = _observe_typed_review(helper, **original)
    if observation is not None:
        read_guarded_review_decision(observation)
    return observation


def observe_typed_native_review(helper, *, native_request, **original):
    """Read a full report from the exact protected native attempt's launch."""
    from ..stokowski_native_guarded_review import GuardedNativeReviewRequest
    from .ordinary_reviewer_decision import check_guarded_review_launch

    evaluation = original.get('evaluation')
    require(type(native_request) is GuardedNativeReviewRequest
            and type(evaluation) is ReviewEvaluationRequest
            and (native_request.turn.issue_id, native_request.turn.run, native_request.scope_sha256,
                 native_request.reviewer_profile_sha256)
            == (evaluation.signal.fence.scope.key.issue_id, evaluation.signal.run,
                evaluation.signal.scope_sha256, evaluation.evaluator_profile_sha256),
            'ordinary_foo_review_guard_native_request')
    proof = _observe_typed_review(helper, **original)
    if proof is None:
        return None
    launch = decode(proof.launch_record, limit=_LIMIT)
    require(launch.get('schema') == 'uif-role-launch/3' and check_guarded_review_launch(launch, proof.launch),
            'ordinary_foo_review_guard_native_launch')
    event = decode(proof.decision_event, limit=16 * 1024)
    return _native_report_result(native_request, event, proof.launch.launch_sha256,
                                 digest(asdict(proof.launch.request)), proof.stopped.evaluator_session)


def observe_current_typed_native_review(helper, *, native_request, slot, launch_sha256, lease_id,
                                        role_policy_sha256, reply=None):
    """Observe the immutable launch prepared by the current Native Pool owner.

    The controller obtains the launch pins from its authenticated owner lookup
    for this request. Reviewer wire inputs must never supply those pins.
    """
    from ..native_model_adapter import TurnKey
    from ..stokowski_native_guarded_review import GuardedNativeReviewRequest

    require(type(helper) is TypedRoleHelper and type(native_request) is GuardedNativeReviewRequest
            and type(native_request.turn) is TurnKey
            and (native_request.turn.stage, native_request.turn.runner) == ('independent-review', 'codex'),
            'ordinary_foo_review_guard_native_request')
    original = native_request.original()
    require(lease_id == 'ordinary-review-' + original
            and slot == digest({'schema': 'uif-role-slot/2', 'lease_id': lease_id}),
            'ordinary_foo_review_guard_native_original')
    for pin in (launch_sha256, role_policy_sha256, native_request.reviewer_profile_sha256):
        pinned_sha(pin)
    proof = _observe_typed_proof(helper, slot, launch_sha256, reply)
    if proof is None:
        return None
    launch, _, _, event, _ = proof
    key = launch.get('key')
    require(set(launch) == {'schema', 'role', 'key', 'slot', 'admission_sha256', 'request_sha256',
                           'projection_sha256', 'policy_sha256'}
            and launch['schema'] == 'uif-role-launch/3' and launch['role'] == 'review'
            and launch['policy_sha256'] == role_policy_sha256 and digest(launch) == launch_sha256
            and type(key) is dict and set(key) == {'original_id', 'issue_id', 'intent_sha256', 'lease_id'}
            and (key['original_id'], key['issue_id'], key['lease_id'])
            == (original, native_request.turn.issue_id, lease_id),
            'ordinary_foo_review_guard_native_launch')
    for pin in (launch['admission_sha256'], launch['request_sha256'], key['intent_sha256']):
        pinned_sha(pin)
    request_sha256 = digest(asdict(native_request))
    event = decode(wire(event), limit=16 * 1024)
    return _native_report_result(native_request, event, launch_sha256, request_sha256)


def _native_report_result(native_request, event, launch_sha256, evaluation_sha256, evaluator_session=None):
    from ..stokowski_native_guarded_review import GuardedNativeReviewResult

    require(event.keys() == {
        'schema', 'request_sha256', 'evaluation_sha256', 'thread_id', 'turn_id', 'native_review', 'report',
    } and event['schema'] == NATIVE_REVIEW_EVENT
        and event['request_sha256'] == launch_sha256
        and event['evaluation_sha256'] == evaluation_sha256
        and event['native_review'] == {
            'request_sha256': digest(asdict(native_request)), 'candidate': native_request.candidate,
        }
        and event['thread_id'] != native_request.author_session_id,
        'ordinary_foo_review_guard_native_event')
    session = token(event['thread_id'])
    require(evaluator_session is None or session == evaluator_session, 'ordinary_foo_review_guard_native_event')
    token(event['turn_id'])
    check_native_report(event['report'], native_request.candidate)
    return GuardedNativeReviewResult(native_request, session, wire(event['report']).decode())
