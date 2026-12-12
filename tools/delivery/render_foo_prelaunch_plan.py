"""Pure candidate renderer. Supplied observations are not authenticated by this tool."""
import math
from dataclasses import dataclass
from pathlib import Path

from uif.effect_authority import Scope, pinned_sha
from uif.handoff_store import digest, require, decode, wire
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinaryIssue, CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_control_inputs import _plan
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_foo_writable_policy import _approved_foo_plan_from_envelope


@dataclass(frozen=True)
class ReviewedIssueScope:
    """Exact issue scope for draft formation while Native admission may be closed."""

    project: str
    scope: Scope
    issue_identifier: str
    scope_sha256: str
    coordinator_epoch: int
    installation_sha256: str


def render_foo_prelaunch_plan(*, ordinary, approved_paths, issue, checkout, now):
    """Render an exact candidate from retained owner input, never mint grant provenance.

    ordinary is an existing ApprovedOrdinaryAdmission wire value, including the
    original grant, reconstruction, retention and workspace pins. No defaults are
    supplied for these independently owned values.
    """
    require(type(now) in (int, float) and math.isfinite(now), 'proposal_clock')
    entry = _plan(ordinary)
    require(type(issue) in (CurrentOrdinaryIssue, ReviewedIssueScope)
            and type(checkout) is CurrentOrdinarySource, 'proposal_observations')
    if type(issue) is CurrentOrdinaryIssue:
        require(issue.eligible is True and issue.claim_disposition == 'claim_absent',
                'proposal_live_eligibility')
    pinned_sha(checkout.bundle_sha256)
    attempt = entry.plan.attempt
    require(attempt.previous is None and attempt.previous_completion_sha256 is None
            and attempt.first_intent_sha256 is None
            and attempt.attempts == (entry.grant.attempt_id,)
            and attempt.expected_grant_sha256 in (None, digest(entry.grant.body()['grant'])),
            'proposal_initial_original')
    require((issue.project, issue.scope, issue.scope_sha256, issue.issue_identifier,
                 issue.installation_sha256, issue.coordinator_epoch) ==
                (entry.plan.project, attempt.scope, attempt.scope_sha256, entry.plan.issue_identifier,
                 entry.installation_sha256, attempt.expected_coordinator_epoch)
            and checkout.source == attempt.source
            and checkout.current_develop == checkout.source.base == checkout.source.head
            and entry.grant.valid_until > now, 'proposal_current_scope_source_expiry')
    require(type(approved_paths) is list and all(type(path) is str for path in approved_paths),
            'proposal_paths')
    # Recompute candidates, but require the independently retained workspace pin.
    from uif.stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryWorkspace
    from uif.stokowski_control_writable_provision import ReviewedWritableControlPlan
    reviewed = ReviewedOrdinaryWorkspace(entry.plan, Path(checkout.bundle), checkout.bundle_sha256,
                                         entry.approved_workspace_sha256)
    require(digest(reviewed.preimage()) == entry.approved_workspace_sha256,
            'proposal_workspace_pin')
    writable = ReviewedWritableControlPlan(reviewed, entry.grant, tuple(approved_paths))
    envelope = dict(schema='uif.foo-writable-author-policy/1',
        installation_sha256=entry.installation_sha256, entries=[dict(ordinary=ordinary,
            approved_paths=approved_paths, decision_sha256=digest(writable.proof()))])
    hint = OrdinaryAdmissionCandidate(issue.project, issue.scope.key.issue_id, issue.scope_sha256)
    _approved_foo_plan_from_envelope(envelope=envelope, hint=hint, policy_pin=digest(envelope),
        installation=entry.installation_sha256, workspace_root=entry.workspace_root,
        observe_source=lambda _: checkout)
    return decode(wire(envelope))
