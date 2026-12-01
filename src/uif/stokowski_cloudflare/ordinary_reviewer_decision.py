"""Explicit reviewer-authored decision joined to independently observed run evidence."""

from dataclasses import asdict, dataclass
import os
import socket

from ..effect_authority import pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import token
from .native_composition import _handoff_directory, _publish_private_original, _retained_handoff_bytes
from .ordinary_evaluator_finalizer import GuardedNoWriteDecision, GuardedNoWriteExit, GuardedNoWriteLaunch
from .ordinary_evaluator_receipts import GuardedEvaluatorReservation, _connected
from .ordinary_guarded_evaluator import read_registered_guarded_profile
from .ordinary_owner_transport import _read_deadline
from .ordinary_review_journal import ReviewCustody, _same_realm

_SCHEMA = 'uif.enrolled-reviewer-authored-decision/1'
_LIMIT = 8192
_ACK = b'{"retained":true}'


@dataclass(frozen=True)
class GuardedProjectionObservation:
    """Installed guard's independently verified same-run projection readback.

    The caller obtains these from the exact trusted broker observation and
    verified return manifest, not from candidate text or a runner exit code.
    """

    launch: GuardedNoWriteLaunch
    stopped: GuardedNoWriteExit
    source_projection_sha256: str
    returned_projection_sha256: str
    output_manifest: bytes
    launch_record: bytes
    terminal_record: bytes
    decision_event: bytes = b''


def check_guarded_review_launch(record, launch):
    """Verify the exact effective broker record and identify a ledger review."""
    fields = {'key', 'slot', 'admission_sha256', 'request_sha256', 'projection_sha256', 'policy_sha256'}
    require(type(record) is dict and type(record.get('key')) is dict,
            'ordinary_reviewer_decision_launch_record')
    key = record['key']
    ledger = record.get('schema') == 'uif-role-launch/2'
    ordinary = record.get('schema') == 'uif-role-launch/3'
    if ordinary:
        require(set(record) == fields | {'schema', 'role'} and record['role'] == 'review'
                and set(key) == {'original_id', 'issue_id', 'intent_sha256', 'lease_id'}
                and key['original_id'] == launch.request.original_id
                and key['issue_id'] == launch.request.signal.fence.scope.key.issue_id
                and record['slot'] == digest({'schema': 'uif-role-slot/2', 'lease_id': launch.lease_id}),
                'ordinary_reviewer_decision_launch_record')
        pinned_sha(key['intent_sha256'])
    elif ledger:
        task = key.get('task')
        require(set(record) == fields | {'schema', 'role'} and record['role'] == 'review'
                and set(key) == {'task', 'workspace_key', 'invocation_id', 'intent_sha256', 'lease_id'}
                and type(task) is dict and set(task) == {
                    'schema', 'store_id', 'row_id', 'snapshot_sha256', 'source_sha256', 'owner',
                    'epoch', 'original_operation_id'} and task['schema'] == 'uif-ledger-task/1'
                and all(type(task[field]) is str and task[field] for field in ('store_id', 'row_id'))
                and key['workspace_key'] == 'ledger-' + digest({n: task[n] for n in ('store_id', 'row_id')})
                and record['slot'] == digest({'schema': 'uif-role-slot/2', 'lease_id': launch.lease_id}),
                'ordinary_reviewer_decision_launch_record')
    else:
        require(set(record) == fields and key.get('role') == 'review'
                and key.get('issue_id') == launch.request.signal.fence.scope.key.issue_id,
                'ordinary_reviewer_decision_launch_record')
    require(key.get('lease_id') == launch.lease_id and record['policy_sha256'] == launch.role_policy_sha256
            and digest(record) == launch.launch_sha256, 'ordinary_reviewer_decision_launch_record')
    return ledger or ordinary


def read_guarded_review_decision(proof):
    """Decode the exact launch-bound event and check any ledger evaluation pin."""
    registered = decode(proof.launch_record, limit=_LIMIT)
    require(proof.launch_record == wire(registered), 'ordinary_reviewer_decision_launch_record')
    ledger = check_guarded_review_launch(registered, proof.launch)
    event = decode(proof.decision_event, limit=_LIMIT)
    fields = {'schema', 'request_sha256', 'thread_id', 'turn_id', 'accepted'}
    bound = event.get('schema') == 'uif.ordinary-guarded-stock-decision/2'
    if bound:
        require(set(event) == fields | {'evaluation_sha256'}
                and event['evaluation_sha256'] == digest(asdict(proof.launch.request)),
                'ordinary_reviewer_decision_event')
    else:
        require(not ledger and set(event) == fields
                and event['schema'] == 'uif.ordinary-guarded-stock-decision/1',
                'ordinary_reviewer_decision_event')
    require(proof.decision_event == wire(event) and event['request_sha256'] == proof.launch.launch_sha256
            and type(event['accepted']) is bool and token(event['thread_id']) == proof.stopped.evaluator_session,
            'ordinary_reviewer_decision_event')
    token(event['turn_id'])
    return event


@dataclass(frozen=True)
class ReviewerAuthoredDecision:
    """One explicit decision authored by the independently enrolled reviewer."""

    original_id: str
    run_id: str
    evidence_sha256: str
    terminal_sha256: str
    output_manifest_sha256: str
    projection_sha256: str
    evaluator_session: str
    accepted: bool

    def __post_init__(self):
        for pin in (self.original_id, self.run_id, self.evidence_sha256,
                    self.terminal_sha256, self.output_manifest_sha256, self.projection_sha256):
            pinned_sha(pin)
        token(self.evaluator_session)
        require(type(self.accepted) is bool, 'ordinary_reviewer_authored_decision')


def _uid(uid):
    require(type(uid) is int and 0 < uid < 2**32 - 1, 'ordinary_reviewer_decision_role')
    return uid


def _wire_decision(binding_sha256, decision):
    require(type(decision) is ReviewerAuthoredDecision, 'ordinary_reviewer_authored_decision')
    return wire({'schema': _SCHEMA, 'binding_sha256': pinned_sha(binding_sha256),
                 'decision': asdict(decision)})


def publish_enrolled_reviewer_decision(connection, *, binding_sha256, reviewer_uid,
                                       decision, timeout=5):
    """Send one explicit decision from existing enrolled reviewer custody.

    The transport authenticates the receiving enrolled role. Its ack proves
    retention only; Control still consumes the independently verified verdict.
    """
    uid = _uid(reviewer_uid)
    require(os.getuid() == os.geteuid() == uid and type(timeout) is int
            and 1 <= timeout <= 60, 'ordinary_reviewer_decision_role')
    raw = _wire_decision(binding_sha256, decision)
    require(len(raw) <= _LIMIT, 'ordinary_reviewer_decision_size')
    with connection:
        connection.settimeout(timeout)
        _connected(connection, uid)
        connection.sendall(raw)
        connection.shutdown(socket.SHUT_WR)
        require(_read_deadline(connection, timeout) == _ACK,
                'ordinary_reviewer_decision_not_retained')


def bind_enrolled_reviewer_decisions(*, custody, profile_sha256, binding_sha256, control_uid,
                                     resolve_reserved, read_projection, timeout=5, local_author=False):
    """Mount authenticated authorship and exact same-original readback.

    Both ends use the existing independent reviewer UID, distinct from Native
    and Control. The installed guard supplies the protected reservation and
    independently verified projection proof; the connected peer supplies an
    explicit accept/reject. A guard, successful exit, or manifest hash alone
    cannot create a decision. Return `author, observe_decision` when the
    approved producer runs inside existing reviewer custody (`local_author`),
    otherwise return its kernel-authenticated ingress and the same observer.
    The observer matches the guarded finalizer callback. No listener is created.
    """
    binding = pinned_sha(binding_sha256)
    require(type(custody) is ReviewCustody and type(control_uid) is int
            and 0 <= control_uid < 2**32-1 and control_uid not in (custody.reviewer_uid, custody.native_uid)
            and callable(resolve_reserved) and callable(read_projection)
            and type(timeout) is int and 1 <= timeout <= 60
            and type(local_author) is bool, 'ordinary_reviewer_decision_binding')
    uid = _uid(custody.reviewer_uid)
    profile = read_registered_guarded_profile(custody, profile_sha256)

    def role():
        require(os.getuid() == os.geteuid() == uid, 'ordinary_reviewer_decision_role')

    def decode_decision(raw):
        body = decode(raw, limit=_LIMIT)
        require(type(body) is dict and set(body) == {'schema', 'binding_sha256', 'decision'}
                and body['schema'] == _SCHEMA and body['binding_sha256'] == binding
                and type(body['decision']) is dict, 'ordinary_reviewer_decision_scope')
        try:
            decision = ReviewerAuthoredDecision(**body['decision'])
        except TypeError:
            require(False, 'ordinary_reviewer_authored_decision')
        require(raw == _wire_decision(binding, decision), 'ordinary_reviewer_authored_decision')
        return decision

    def validate(decision, selection):
        require(type(selection) is GuardedEvaluatorReservation,
                'ordinary_reviewer_decision_reservation')
        request = selection.request
        _same_realm(custody, request.signal)
        require(request.reviewer == custody.reviewer and request.evaluator_profile_sha256 == profile.fingerprint()
                and selection.evaluator_run_id == decision.run_id
                and request.evidence_sha256 == decision.evidence_sha256
                and request.original_id == decision.original_id == digest({
                    'schema': 'uif.ordinary-review-run/1', 'signal': asdict(request.signal),
                }), 'ordinary_reviewer_decision_reservation')
        proof = read_projection(selection)
        require(type(proof) is GuardedProjectionObservation and type(proof.launch) is GuardedNoWriteLaunch
                and type(proof.stopped) is GuardedNoWriteExit
                and proof.launch.request == request and proof.launch.run_id == selection.evaluator_run_id
                and proof.launch.role_policy_sha256 == profile.role_policy_sha256,
                'ordinary_reviewer_decision_guard')
        launch, stopped = proof.launch, proof.stopped
        require((stopped.launch_sha256, stopped.lease_id, stopped.role_policy_sha256) ==
                (launch.launch_sha256, launch.lease_id, launch.role_policy_sha256)
                and stopped.mode == 'read-only' and stopped.state == 'exited-clean'
                and stopped.child_tree_gone is True and stopped.turn_completed is True
                and stopped.no_write_scope_verified is True
                and stopped.evaluator_session == decision.evaluator_session != request.signal.fence.owner_session
                and stopped.terminal_sha256 == decision.terminal_sha256
                and stopped.outputs_sha256 == decision.output_manifest_sha256
                and proof.source_projection_sha256 == proof.returned_projection_sha256 == decision.projection_sha256,
                'ordinary_reviewer_decision_guard')
        # Recompute the installed helper's canonical bindings, not a
        # caller's projection strings. Live custody and clean-stop
        # authentication belong to the enrolled read_projection port.
        registered = decode(proof.launch_record, limit=_LIMIT)
        require(type(registered) is dict, 'ordinary_reviewer_decision_launch_record')
        require(registered.get('projection_sha256') == decision.projection_sha256,
                'ordinary_reviewer_decision_launch_record')
        terminal = decode(proof.terminal_record, limit=_LIMIT)
        require(type(terminal) is dict and terminal.get('request') == launch.launch_sha256
                and terminal.get('state') == 'exited-clean'
                and terminal.get('output_sha256') == decision.output_manifest_sha256
                and proof.terminal_record == wire(terminal)
                and digest(terminal) == decision.terminal_sha256,
                'ordinary_reviewer_decision_terminal_record')
        # This is the installed broker's manifest format. Verify the exact
        # bytes and projection in the manifest, never inspect its text outputs
        # to infer acceptance or use their presence as a verdict.
        manifest = decode(proof.output_manifest, limit=_LIMIT)
        require(type(manifest) is dict and set(manifest) == {'workspace_sha256', 'artifacts'}
                and manifest['workspace_sha256'] == proof.returned_projection_sha256
                and type(manifest['artifacts']) is dict
                and {'stdout.jsonl', 'stderr.log', 'decision-event.json'} <= manifest['artifacts'].keys()
                and manifest['artifacts'].keys() <= {'stdout.jsonl', 'stderr.log', 'final-message.txt', 'decision-event.json'}
                and proof.output_manifest == wire(manifest)
                and digest(manifest) == decision.output_manifest_sha256,
                'ordinary_reviewer_decision_manifest')
        for artifact_pin in manifest['artifacts'].values():
            pinned_sha(artifact_pin)
        event = read_guarded_review_decision(proof)
        require(manifest['artifacts']['decision-event.json'] == digest(event)
                and event['accepted'] == decision.accepted and event['thread_id'] == decision.evaluator_session,
                'ordinary_reviewer_decision_event')
        return launch, stopped

    def name(original_id):
        return pinned_sha(original_id) + '.reviewer-authored-decision'

    def author(decision):
        role()
        raw = _wire_decision(binding, decision)
        validate(decision, resolve_reserved(decision.original_id))
        with _handoff_directory(custody.directory) as fd:
            leaf = name(decision.original_id)
            try:
                _publish_private_original(fd, leaf, raw, prefix='.reviewer-authored-decision-')
            except FileExistsError:
                pass
            require(_retained_handoff_bytes(fd, leaf, _LIMIT) == raw,
                    'ordinary_reviewer_decision_original_changed')
            os.fsync(fd)

    def ingress(connection):
        with connection:
            role()
            _connected(connection, uid)
            author(decode_decision(_read_deadline(connection, timeout)))
            connection.sendall(_ACK)

    def observe_decision(launch, stopped):
        role()
        require(type(launch) is GuardedNoWriteLaunch and type(stopped) is GuardedNoWriteExit,
                'ordinary_reviewer_decision_guard')
        original_id = launch.request.original_id
        with _handoff_directory(custody.directory) as fd:
            try:
                raw = _retained_handoff_bytes(fd, name(original_id), _LIMIT)
            except FileNotFoundError:
                return None
        decision = decode_decision(raw)
        require(launch.request.original_id == decision.original_id
                and (launch, stopped) == validate(decision, resolve_reserved(original_id)),
                'ordinary_reviewer_decision_original_changed')
        return GuardedNoWriteDecision(launch.request, launch.run_id, stopped.terminal_sha256,
            stopped.outputs_sha256, digest(decode(raw, limit=_LIMIT)), custody.reviewer,
            stopped.evaluator_session, decision.accepted)

    return (author if local_author else ingress), observe_decision


def bind_same_role_no_write_evaluator(*, custody, profile_sha256, binding_sha256,
                                      control_uid, resolve_launch, read_projection,
                                      open_reviewer_connection, observe_reviewer_receipt):
    """Connect protected authoring to the existing guarded-run publication.

    This is the fixed same-UID composition for the enrolled reviewer whose
    guarded evaluator is hosted in its own custody. The installed runner
    supplies its authoritative launch/projection and the explicit decision.
    These ports never infer a verdict or start a turn. A distinct evaluator
    UID needs the existing authenticated cross-role bridge instead.
    """
    from .ordinary_evaluator_finalizer import bind_guarded_no_write_runtime

    require(type(custody) is ReviewCustody
            and all(callable(p) for p in (resolve_launch, read_projection,
                open_reviewer_connection, observe_reviewer_receipt)),
            'ordinary_reviewer_decision_binding')

    def observe_exit(launch):
        reservation = GuardedEvaluatorReservation(launch.request, launch.run_id)
        proof = read_projection(reservation)
        if proof is None:
            return None
        require(type(proof) is GuardedProjectionObservation and proof.launch == launch,
                'ordinary_reviewer_decision_guard')
        return proof.stopped

    def observe_authored(launch, stopped):
        return read_authored(launch, stopped)

    reserve, resolve, publish = bind_guarded_no_write_runtime(
        binding_sha256=binding_sha256, reviewer_uid=custody.reviewer_uid,
        open_reviewer_connection=open_reviewer_connection,
        observe_reviewer_receipt=observe_reviewer_receipt,
        directory=custody.directory, evaluator_uid=custody.reviewer_uid,
        native_uid=custody.native_uid, reviewer=custody.reviewer,
        profile_sha256=profile_sha256, resolve_launch=resolve_launch,
        observe_exit=observe_exit, observe_decision=observe_authored)
    author, read_authored = bind_enrolled_reviewer_decisions(
        custody=custody, profile_sha256=profile_sha256,
        binding_sha256=binding_sha256, control_uid=control_uid,
        resolve_reserved=resolve, read_projection=read_projection,
        local_author=True)
    return reserve, resolve, author, publish
