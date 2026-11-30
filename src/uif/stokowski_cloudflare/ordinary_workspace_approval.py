"""Join an authenticated native placement read with independent Control policy."""
from dataclasses import dataclass

from ..effect_authority import pinned_sha
from ..handoff_store import decode, digest, require, wire
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_admission_evidence import ApprovedOrdinaryAdmission, AuthenticatedOrdinaryWorkspace
from .ordinary_admission_reconcile import WorkspaceAbsent
from .ordinary_provisioning_caller import ReviewedOrdinaryProvisioning, ReviewedOrdinaryWorkspace

_LIMIT = 16_384


@dataclass(frozen=True)
class ApprovedPlacedWorkspace:
    """Existing authenticated Control approval, not a native observer response."""
    workspace_receipt_sha256: str
    approved_provisioning_sha256: str


def bind_workspace_approval(*, resolve_authorized_plan, observe_native, read_policy_approval):
    """Return the Control-side observation port used by standing admission.

    The installed owner binds distinct authenticated native and Control reads.
    The Control reader returns an already approved exact preimage digest; this
    bridge never generates approval or sends a placement/grant action.
    """
    require(all(map(callable, (resolve_authorized_plan, observe_native, read_policy_approval))),
            'ordinary_workspace_approval_ports')

    def observe(hint, reviewed):
        require(type(hint) is OrdinaryAdmissionCandidate and type(reviewed) is ReviewedOrdinaryWorkspace,
                'ordinary_workspace_approval_input')
        plan = reviewed.plan
        require((plan.project, plan.attempt.scope.key.issue_id, plan.attempt.scope_sha256)
                == (hint.project, hint.issue_id, hint.scope_sha256)
                and digest(reviewed.preimage()) == reviewed.approved_workspace_sha256,
                'ordinary_workspace_approval_scope')
        authorized = resolve_authorized_plan(hint)
        require(type(authorized) is ApprovedOrdinaryAdmission and authorized.plan == plan
                and authorized.approved_workspace_sha256 == reviewed.approved_workspace_sha256,
                'ordinary_workspace_approval_unresolved')

        native = observe_native(hint, reviewed)
        if type(native) is WorkspaceAbsent:
            require(native == WorkspaceAbsent(hint, reviewed.approved_workspace_sha256),
                    'ordinary_workspace_approval_absence_changed')
            return native
        if native is None:
            return None
        require(type(native) is dict and native.keys() == {'workspace', 'workspace_receipt_sha256'}
                and type(native['workspace']) is dict,
                'ordinary_workspace_approval_native_shape')
        raw = wire(native['workspace'])
        value = decode(raw, limit=_LIMIT)
        receipt = pinned_sha(native['workspace_receipt_sha256'])
        require(value.keys() == {'path', 'device', 'inode', 'git_config_sha256', 'prepared_tree_sha256'}
                and value['path'] == str(authorized.workspace_root / plan.issue_identifier)
                and type(value['device']) is int and value['device'] >= 0
                and type(value['inode']) is int and value['inode'] > 0
                and digest(value) == receipt, 'ordinary_workspace_approval_native_receipt')
        pinned_sha(value['git_config_sha256'])
        pinned_sha(value['prepared_tree_sha256'])

        approved = read_policy_approval(hint, receipt)
        if approved is None:
            return None
        require(type(approved) is ApprovedPlacedWorkspace and approved.workspace_receipt_sha256 == receipt,
                'ordinary_workspace_approval_policy_receipt')
        candidate = ReviewedOrdinaryProvisioning(plan, authorized.grant, raw,
                                                approved.approved_provisioning_sha256)
        candidate.verified()
        return AuthenticatedOrdinaryWorkspace(plan, authorized.grant.worker_session,
            pinned_sha(authorized.installation_sha256), raw, receipt, approved.approved_provisioning_sha256)

    return observe
