"""Join an authenticated native placement read with independent Control policy."""
from dataclasses import asdict, dataclass
import os
from pathlib import Path

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import decode, digest, require, wire
from .launcher import OrdinaryAdmissionCandidate
from .native_composition import _retain_handoff_original
from .ordinary_owner_dispatch import _dispatch_root
from .remote_authority import is_authority_transport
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
    require(callable(read_policy_approval), 'ordinary_workspace_approval_ports')
    return _bind(resolve_authorized_plan, observe_native,
                 lambda hint, authorized, workspace, receipt: read_policy_approval(hint, receipt))


def _bind(resolve_authorized_plan, observe_native, decide):
    require(all(map(callable, (resolve_authorized_plan, observe_native, decide))),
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

        approved = decide(hint, authorized, value, receipt)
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


def bind_control_workspace_decision(*, resolve_authorized_plan, observe_native, root,
                                    control_identity, native_uid, control_uid,
                                    installation_sha256, transport):
    """Record the exact placement decision under the existing Control policy.

    resolve_authorized_plan must be the installed evidence resolver's current
    approved-plan/claim/source check. observe_native is the installed, mutually
    authenticated native observer. Neither may be derived from the hint.
    This action persists a decision for the existing immutable approved plan,
    never writes a workspace or sends a grant, and cannot widen the plan.
    """
    require(type(control_identity) is AuthorityIdentity and is_authority_transport(transport)
            and isinstance(root, Path) and root.is_absolute() and root != Path('/')
            and all(type(uid) is int and 0 <= uid < 2**32-1 for uid in (native_uid, control_uid))
            and native_uid != control_uid and os.geteuid() == control_uid,
            'ordinary_workspace_decision_custody')
    installation = pinned_sha(installation_sha256)
    identity = asdict(control_identity)

    def decide(hint, authorized, workspace, receipt):
        plan, grant = authorized.plan, authorized.grant
        status = transport.request('/v1/status')
        require(type(status) is dict and status.get('role') == 'control'
                and status.get('stopped') is False
                and all(status.get(key) == value for key, value in identity.items())
                and status.get('installation_sha256') == status.get('commissioned_sha256')
                    == authorized.installation_sha256 == installation
                and type(status.get('coordinator_epoch')) is int
                and status['coordinator_epoch'] == plan.attempt.expected_coordinator_epoch
                and grant.worker_session != control_identity.session_id,
                'ordinary_workspace_decision_control_status')
        current = resolve_authorized_plan(hint)
        require(type(current) is ApprovedOrdinaryAdmission and current == authorized,
                'ordinary_workspace_decision_authorization_changed')
        approval = digest({'plan': asdict(plan), 'grant': grant.body(), 'workspace': workspace})
        key = digest({'scope': asdict(plan.attempt.scope), 'attempt': grant.attempt_id})
        record = wire({'schema': 'uif.ordinary-placement-decision/1', 'control': identity,
                       'installation_sha256': installation, 'original': key,
                       'workspace_receipt_sha256': receipt, 'approved_provisioning_sha256': approval})
        with _dispatch_root(root):
            _retain_handoff_original(root, key + '.placement-decision', record, _LIMIT)
        return ApprovedPlacedWorkspace(receipt, approval)

    return _bind(resolve_authorized_plan, observe_native, decide)
