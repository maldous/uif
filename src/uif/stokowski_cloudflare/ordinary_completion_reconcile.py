"""Observe retained native completion notices from the existing Control lifecycle."""
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

from ..effect_authority import ClaimFence
from ..handoff_store import Hold, digest, require
from ..stokowski_foo_retirement_fence import shared_retirement_fence
from .native_composition import OrdinaryCompletionSignal, _handoff_directory, _retained_handoff_bytes
from .ordinary_completion_caller import _LIMIT, _NAME
from .ordinary_owner_dispatch import (
    RetainedOrdinaryCompletion, _dispatch_root, mount_completion_intake, mount_completion_observer,
)
from .read_only_settlement import accepted_completion


@dataclass(frozen=True)
class CompletionReconcileOutcome:
    signal: OrdinaryCompletionSignal
    status: str
    receipt: dict | None = None


@dataclass(frozen=True)
class ControlCompletionRetainedEvent:
    """Non-authoritative wake hint emitted after an exact Control outcome."""

    signal: OrdinaryCompletionSignal
    completion_sha256: str

    def __post_init__(self):
        require(type(self.signal) is OrdinaryCompletionSignal
                and self.completion_sha256 == self.signal.completion_sha256,
                'ordinary_completion_reconcile_retained_event')


def _reserved(root, selector):
    directory = root / digest(selector.key())
    with _dispatch_root(root):
        # Missing journal root is not absence. A missing child or final
        # reservation under the verified root constitutes local absence.
        try:
            directory.lstat()
        except FileNotFoundError:
            return False
        with _handoff_directory(directory) as fd:
            try:
                _retained_handoff_bytes(fd, _NAME, _LIMIT)
            except FileNotFoundError:
                return False
    return True


def bind_completion_reconciliation(*, root, transport, control_identity,
                                    installation_sha256, projects, resolve_reviewed,
                                    on_retained_completion=None):
    """One bounded pass over exact signals obtained from trusted native custody.

    The caller must provide an existing lifecycle and the retained-signal read
    provider, not untrusted transport hints or unverified filesystem paths.
    resolve_reviewed returns None for a verdict not yet available. Unknown or
    failed reads hold only the affected original. The existing Control caller
    atomically reserves a first send; this pass never replays a reserved send.
    """
    require(isinstance(root, Path) and callable(resolve_reviewed)
            and (on_retained_completion is None or callable(on_retained_completion)),
            'ordinary_completion_reconcile_binding')
    enabled = frozenset(projects)
    require(bool(enabled), 'ordinary_completion_reconcile_binding')
    binding = dict(root=root, transport=transport, control_identity=control_identity,
                   installation_sha256=installation_sha256)

    def notify_retained(signal):
        if on_retained_completion is None:
            return
        try:
            on_retained_completion(ControlCompletionRetainedEvent(
                signal, signal.completion_sha256))
        except Exception:
            # Event delivery cannot turn a verified retained original into a
            # retry, release, or fabricated completion. The normal tick can
            # reconcile it later.
            return

    def process(signal):
        require(type(signal) is OrdinaryCompletionSignal and type(signal.fence) is ClaimFence
                and signal.project in enabled, 'ordinary_completion_reconcile_source')
        selector = RetainedOrdinaryCompletion(signal.fence.scope, signal.claim_request_id, signal.attempt_id)
        if _reserved(root, selector):
            reply = mount_completion_observer(**binding, resolve_retained=lambda: selector)()
        else:
            reviewed = resolve_reviewed(signal)
            if reviewed is None:
                return CompletionReconcileOutcome(signal, 'awaiting-review')
            # A parallel pass may reserve while the reviewer is being read.
            # Intake uses the same one-original Control caller;
            # its atomic reservation arbitrates the final read/send race.
            reply = mount_completion_intake(**binding, projects=enabled,
                                            resolve_reviewed=lambda _: reviewed)(signal)
        require(type(reply) is dict and reply.keys() == {'completion'}
                and accepted_completion(reply['completion'], signal.fence, signal.completion_sha256),
                'ordinary_completion_reconcile_receipt')
        outcome = CompletionReconcileOutcome(signal, 'accepted', reply)
        notify_retained(signal)
        return outcome

    def reconcile(signals):
        outcomes = []
        for signal in signals:
            try:
                is_uif = type(signal) is OrdinaryCompletionSignal and signal.project == 'UIF'
                with shared_retirement_fence() if is_uif else nullcontext():
                    outcomes.append(process(signal))
            except (Hold, OSError):
                outcomes.append(CompletionReconcileOutcome(signal, 'held'))
        return tuple(outcomes)

    return reconcile


def bind_reviewer_verdict_wake_receiver(*, reconcile):
    """Handle a reviewer wake through the existing authenticated verdict reader.

    The enrolled socket listener retains its existing ACL and must enqueue this
    callback outside the reviewer request. This helper creates no endpoint and
    trusts neither the event acknowledgement nor an absent decision: the
    supplied reconciliation closure reads the exact retained reviewer evidence.
    """
    require(callable(reconcile), 'ordinary_completion_reconcile_wake_binding')

    def receive(event):
        from .ordinary_review_worker import ReviewerVerdictRetainedEvent

        require(type(event) is ReviewerVerdictRetainedEvent,
                'ordinary_completion_reconcile_wake_event')
        outcomes = reconcile((event.signal,))
        require(type(outcomes) is tuple and len(outcomes) == 1
                and type(outcomes[0]) is CompletionReconcileOutcome
                and outcomes[0].signal == event.signal,
                'ordinary_completion_reconcile_wake_outcome')
        return outcomes[0]

    return receive
