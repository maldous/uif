"""Connect one exact ordinary candidate across existing enrolled owner actions."""

from dataclasses import dataclass

from ..handoff_store import Hold, digest, require
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_admission_evidence import AuthenticatedOrdinaryWorkspace
from .ordinary_provisioning_caller import ReviewedOrdinaryProvisioning, ReviewedOrdinaryWorkspace


@dataclass(frozen=True)
class WorkspaceAbsent:
    """Authenticated no-intent, no-stage, no-target disposition for one original.

    The enrolled native observer must establish this disposition, including no
    unresolved prior operation. Missing replies and files alone are not absence.
    """
    hint: OrdinaryAdmissionCandidate
    approved_workspace_sha256: str


def reconcile_ordinary_admission(hint, *, verify_workspace, observe_workspace, prepare_workspace,
                                 resolve_provisioning, publish_provisioning):
    """Execute one owner-side reconciliation, not a queue or authority source.

    Trusted ports are commissioned by the owner:
    * verify_workspace(hint) -> ReviewedOrdinaryWorkspace
    * observe_workspace(hint, reviewed) -> WorkspaceAbsent or
      AuthenticatedOrdinaryWorkspace; anything else is unresolved
    * prepare_workspace(hint, reviewed) -> ignored; native role only
    * resolve_provisioning(hint, retained_receipt) -> ReviewedOrdinaryProvisioning
    * publish_provisioning(hint, reviewed_provisioning) -> existing owner result

    Control resolution must independently verify the retained receipt, current
    claim/scope/source and issuance approval. Journalled provisioning retains
    responsibility for resolving original grant uncertainty rather than replay.
    """
    require(type(hint) is OrdinaryAdmissionCandidate
            and all(callable(port) for port in (verify_workspace, observe_workspace,
                prepare_workspace, resolve_provisioning, publish_provisioning)),
            'ordinary_admission_reconcile_binding')
    prepared = verify_workspace(hint)
    require(type(prepared) is ReviewedOrdinaryWorkspace, 'ordinary_admission_reconcile_verified')
    plan = prepared.plan
    require((plan.project, plan.attempt.scope.key.issue_id, plan.attempt.scope_sha256)
            == (hint.project, hint.issue_id, hint.scope_sha256)
            and digest(prepared.preimage()) == prepared.approved_workspace_sha256,
            'ordinary_admission_reconcile_scope')
    observed = observe_workspace(hint, prepared)
    if type(observed) is WorkspaceAbsent:
        require(observed == WorkspaceAbsent(hint, prepared.approved_workspace_sha256),
                'ordinary_admission_reconcile_absence_changed')
        try:
            prepare_workspace(hint, prepared)
        except (Hold, OSError, RuntimeError):
            # These errors do not prove that the native action had no effect.
            pass
        # A prep transport response, even success, is not retained evidence.
        observed = observe_workspace(hint, prepared)
    require(type(observed) is AuthenticatedOrdinaryWorkspace and observed.plan == plan,
            'ordinary_admission_reconcile_workspace_unresolved')
    reviewed = resolve_provisioning(hint, observed)
    require(type(reviewed) is ReviewedOrdinaryProvisioning and reviewed.plan == plan
            and reviewed.grant.worker_session == observed.worker_session
            and reviewed.workspace == observed.workspace
            and reviewed.approved_sha256 == observed.approved_provisioning_sha256,
            'ordinary_admission_reconcile_provisioning_changed')
    reviewed.verified()
    return publish_provisioning(hint, reviewed)
