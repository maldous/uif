"""Join existing owner evidence for ordinary admission. This adapter has no effects."""

from dataclasses import dataclass
from pathlib import Path

from ..effect_authority import Scope, SourcePin, pinned_sha
from ..handoff_store import decode, digest, require, wire
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_grant_caller import FirstOrdinaryGrant
from .ordinary_provisioning import OrdinaryPlan
from .ordinary_provisioning_caller import ReviewedOrdinaryProvisioning, ReviewedOrdinaryWorkspace

_MAX = 16_384


@dataclass(frozen=True)
class ApprovedOrdinaryAdmission:
    """Existing trusted role authorisation, never computed from the hint."""
    plan: OrdinaryPlan
    grant: FirstOrdinaryGrant
    workspace_root: Path
    approved_workspace_sha256: str
    installation_sha256: str


@dataclass(frozen=True)
class CurrentOrdinaryIssue:
    """Independent enrolled read of immutable Linear scope and claim disposition."""
    project: str
    scope: Scope
    issue_identifier: str
    scope_sha256: str
    eligible: bool
    claim_disposition: str
    coordinator_epoch: int
    installation_sha256: str


@dataclass(frozen=True)
class CurrentOrdinarySource:
    """Trusted Git observation: current exact approved ref and its private bundle."""
    source: SourcePin
    current_develop: str
    bundle: Path
    bundle_sha256: str


@dataclass(frozen=True)
class AuthenticatedOrdinaryWorkspace:
    """Exact native original and an independent disposition for Control publication."""
    plan: OrdinaryPlan
    worker_session: str
    installation_sha256: str
    workspace: bytes
    workspace_receipt_sha256: str
    approved_provisioning_sha256: str


def bind_current_issue_observer(*, observe_native_scope, observe_authority_issue,
                                coalesce_native_scope=False):
    """Join two authenticated owner reads without deriving eligibility from a digest.

    Both callbacks are installed by the enrolled owner. The native callback
    observes an original receipt, not the async scope-reader invocation itself.
    """
    require(callable(observe_native_scope) and callable(observe_authority_issue)
            and type(coalesce_native_scope) is bool,
            'ordinary_current_issue_observers')

    def observe(hint):
        require(type(hint) is OrdinaryAdmissionCandidate, 'ordinary_current_issue_hint')
        current = observe_authority_issue(hint)
        require(type(current) is CurrentOrdinaryIssue and type(current.scope) is Scope
                and (current.project, current.scope.key.issue_id, current.scope_sha256) ==
                (hint.project, hint.issue_id, pinned_sha(hint.scope_sha256)),
                'ordinary_current_issue_authority_mismatch')
        if coalesce_native_scope:
            # The immediately preceding Native authority observation already
            # carries the exact approved project scope.  The protected paired
            # composition may pass it back to the same enrolled Native owner
            # so its independent tracker read can bind to that observation
            # without repeating the advisory project lookup.  This never
            # authorises a mutation: later grant paths keep their current
            # evidence and CAS checks.
            native = observe_native_scope(hint, current)
        else:
            # Preserve the established one-argument owner contract for mixed
            # versions and every composition without paired batch support.
            native = observe_native_scope(hint)
        require(type(native) is dict and native.keys() == {'issue_id', 'identifier', 'scope_sha256'}
                and (native['issue_id'], native['identifier'], native['scope_sha256']) ==
                (current.scope.key.issue_id, current.issue_identifier, current.scope_sha256),
                'ordinary_current_issue_native_mismatch')
        return current

    return observe


class OrdinaryAdmissionEvidence:
    """Callable owner resolver ports are commissioned externally, not by this adapter.

    Authorization accepts only existing owner-approved actions. Issue/source
    readers independently observe current enrolled Linear/authority and canonical
    Git state (source includes fresh develop and verified ancestry). Workspace
    reader binds the authenticated native receipt and independent Control approval.
    These are reads, not polling, provider, credential or destination selection.
    """

    @classmethod
    def from_owner_observations(cls, *, authorization, observe_native_scope,
                                observe_authority_issue, observe_source, observe_workspace,
                                coalesce_native_scope=False):
        return cls(authorization=authorization, observe_source=observe_source,
                   observe_workspace=observe_workspace, observe_issue=bind_current_issue_observer(
                       observe_native_scope=observe_native_scope,
                       observe_authority_issue=observe_authority_issue,
                       coalesce_native_scope=coalesce_native_scope))

    def __init__(self, *, authorization, observe_issue, observe_source, observe_workspace):
        require(all(callable(read) for read in (authorization, observe_issue, observe_source, observe_workspace)),
                'ordinary_admission_evidence_ports')
        self._authorization = authorization
        self._observe_issue = observe_issue
        self._observe_source = observe_source
        self._observe_workspace = observe_workspace

    def _approved(self, hint):
        require(type(hint) is OrdinaryAdmissionCandidate, 'ordinary_admission_evidence_hint')
        selected = self._authorization(hint)
        require(type(selected) is ApprovedOrdinaryAdmission and type(selected.plan) is OrdinaryPlan
                and type(selected.grant) is FirstOrdinaryGrant,
                'ordinary_admission_evidence_authorization_unresolved')
        plan, grant = selected.plan, selected.grant
        attempt = plan.attempt
        root = selected.workspace_root
        require(type(root) is type(Path()) and root.is_absolute() and root != Path('/') and '..' not in root.parts
                and (plan.project, attempt.scope.key.issue_id, attempt.scope_sha256) ==
                    (hint.project, hint.issue_id, hint.scope_sha256)
                and (grant.scope, grant.source, grant.reconstruction_sha256, grant.attempt_id) ==
                    (attempt.scope, attempt.source, attempt.reconstruction_sha256, attempt.attempts[0]),
                'ordinary_admission_evidence_authorization_changed')
        pinned_sha(selected.approved_workspace_sha256)
        pinned_sha(selected.installation_sha256)
        issue = self._observe_issue(hint)
        require(type(issue) is CurrentOrdinaryIssue and issue.eligible is True
                and issue.claim_disposition == 'claim_absent'
                and type(issue.coordinator_epoch) is int
                and (issue.project, issue.scope, issue.issue_identifier, issue.scope_sha256,
                     issue.coordinator_epoch, issue.installation_sha256) ==
                    (plan.project, attempt.scope, plan.issue_identifier, attempt.scope_sha256,
                     attempt.expected_coordinator_epoch, selected.installation_sha256),
                'ordinary_admission_evidence_issue_unresolved')
        source = self._observe_source(attempt.source)
        require(type(source) is CurrentOrdinarySource and source.source == attempt.source
                and source.current_develop == attempt.source.base,
                'ordinary_admission_evidence_source_changed')
        reviewed = ReviewedOrdinaryWorkspace(plan, source.bundle, source.bundle_sha256,
                                              selected.approved_workspace_sha256)
        require(digest(reviewed.preimage()) == selected.approved_workspace_sha256,
                'ordinary_admission_evidence_bundle_changed')
        return selected, reviewed

    def authorized_plan(self, hint):
        """Return the current plan checked against enrolled issue and source evidence."""
        return self._approved(hint)[0]

    def workspace(self, hint):
        """Return the exact existing native workspace caller's accepted inputs."""
        return self._approved(hint)[1]

    def workspace_for_mount(self, hint, workspace_roots):
        selected, reviewed = self._approved(hint)
        mounted = workspace_roots.get(hint.project)
        require(isinstance(mounted, (str, Path)) and Path(mounted) == selected.workspace_root,
                'ordinary_admission_evidence_mounted_root_changed')
        return reviewed

    def provisioning(self, hint):
        """Join an original authenticated workspace receipt, never invoke it."""
        selected, reviewed = self._approved(hint)
        return self._bound_provisioning(selected, reviewed, self._observe_workspace(hint))

    def provisioning_from_observation(self, hint, native_receipt):
        """Control consumes the existing authenticated custodian observation."""
        selected, reviewed = self._approved(hint)
        return self._bound_provisioning(selected, reviewed, native_receipt)

    @staticmethod
    def _bound_provisioning(selected, reviewed, original):
        plan, grant = reviewed.plan, selected.grant
        require(type(original) is AuthenticatedOrdinaryWorkspace and original.plan == plan
                and original.worker_session == grant.worker_session
                and original.installation_sha256 == selected.installation_sha256
                and type(original.workspace) is bytes and len(original.workspace) <= _MAX,
                'ordinary_admission_evidence_workspace_original')
        observation = decode(original.workspace, limit=_MAX)
        require(type(observation) is dict and original.workspace == wire(observation)
                and observation.keys() == {'path', 'device', 'inode', 'git_config_sha256', 'prepared_tree_sha256'}
                and observation['path'] == str(selected.workspace_root / plan.issue_identifier)
                and type(observation['device']) is int and observation['device'] >= 0
                and type(observation['inode']) is int and observation['inode'] > 0
                and digest(observation) == pinned_sha(original.workspace_receipt_sha256),
                'ordinary_admission_evidence_workspace_receipt')
        pinned_sha(observation['git_config_sha256'])
        pinned_sha(observation['prepared_tree_sha256'])
        result = ReviewedOrdinaryProvisioning(plan, grant, original.workspace,
                                             original.approved_provisioning_sha256)
        result.verified()
        return result
