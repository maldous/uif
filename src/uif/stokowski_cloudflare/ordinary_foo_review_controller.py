"""Controller-UID bridge for the enrolled independent Foo reviewer.

It is intentionally unable to author a verdict: it only reserves/observes a
typed role launch after independently re-reading the exact Native result.
"""

from dataclasses import asdict, dataclass
import os

from ..handoff_store import decode, digest, require, wire
from .ordinary_review_journal import ReviewCustody, verified_review_verdict
from .ordinary_review_worker import ReviewEvaluationRequest
from .ordinary_reviewer_decision import GuardedProjectionObservation
from .ordinary_guarded_evaluator import PreparedGuardedEvaluation


@dataclass(frozen=True)
class ControllerReviewGuard:
    """Fixed controller hooks from the protected typed-role launch runtime."""

    controller_uid: int
    reviewer_uid: int
    custody: ReviewCustody
    read_native_result: object
    prepare_role_launch: object
    start_role_launch: object
    observe_role_launch: object

    def __post_init__(self):
        require(type(self.controller_uid) is int and type(self.reviewer_uid) is int
                and self.controller_uid == 879 and self.reviewer_uid == 883
                and type(self.custody) is ReviewCustody and self.custody.reviewer_uid == self.reviewer_uid
                and all(callable(item) for item in (self.read_native_result,
                    self.prepare_role_launch, self.start_role_launch, self.observe_role_launch)),
                'ordinary_foo_review_controller_binding')

    def _current(self, request):
        require(type(request) is ReviewEvaluationRequest and request.reviewer == self.custody.reviewer,
                'ordinary_foo_review_controller_request')
        current = self.read_native_result(request.signal)
        # Recompute the exact no-write input seal from Native-owned result
        # bytes. A reviewer's packet cannot choose a different projection.
        pins = asdict(verified_review_verdict(self.custody, current, verdict=False))
        del pins['accepted']
        require(digest(pins) == request.evidence_sha256,
                'ordinary_foo_review_controller_native_seal')
        return current

    def prepare(self, request):
        """Create/read the one exact typed reservation under UID 879."""
        require(os.getuid() == os.geteuid() == self.controller_uid,
                'ordinary_foo_review_controller_role')
        current = self._current(request)
        prepared = self.prepare_role_launch(request, current)
        require(type(prepared) is PreparedGuardedEvaluation and prepared.evaluation == request,
                'ordinary_foo_review_controller_prepared')
        return prepared

    def start(self, request):
        """Hand the existing protected reservation to the one-shot role helper."""
        require(os.getuid() == os.geteuid() == self.controller_uid,
                'ordinary_foo_review_controller_role')
        current = self._current(request)
        self.start_role_launch(request, current)

    def observe(self, request):
        """Observe the same typed reservation; never infer a decision from exit."""
        require(os.getuid() == os.geteuid() == self.controller_uid,
                'ordinary_foo_review_controller_role')
        current = self._current(request)
        proof = self.observe_role_launch(request, current)
        if proof is None:
            return None
        require(type(proof) is GuardedProjectionObservation and proof.launch.request == request
                and proof.stopped.launch_sha256 == proof.launch.launch_sha256
                and proof.stopped.lease_id == proof.launch.lease_id
                and proof.stopped.mode == 'read-only' and proof.stopped.state == 'exited-clean'
                and proof.stopped.child_tree_gone is True and proof.stopped.turn_completed is True
                and proof.stopped.no_write_scope_verified is True,
                'ordinary_foo_review_controller_projection')
        event = decode(proof.decision_event, limit=8192)
        require(proof.decision_event == wire(event) and type(event) is dict and set(event) == {
            'schema', 'request_sha256', 'thread_id', 'turn_id', 'accepted'}
                and event['schema'] == 'uif.ordinary-guarded-stock-decision/1'
                and event['request_sha256'] == proof.launch.launch_sha256
                and event['thread_id'] == proof.stopped.evaluator_session
                and type(event['turn_id']) is str and type(event['accepted']) is bool,
                'ordinary_foo_review_controller_decision_event')
        return proof


def bind_controller_review_guard_listener(*, guard, release_sha256, profile_sha256):
    """Mount the reviewer-only transport around this controller's fixed hooks."""
    from .ordinary_review_guard_transport import bind_controller_review_guard_ingress

    require(type(guard) is ControllerReviewGuard, 'ordinary_foo_review_controller_binding')
    return bind_controller_review_guard_ingress(
        control_uid=guard.controller_uid, reviewer_uid=guard.reviewer_uid,
        release_sha256=release_sha256, profile_sha256=profile_sha256,
        prepare=guard.prepare, start=guard.start, observe=guard.observe)
