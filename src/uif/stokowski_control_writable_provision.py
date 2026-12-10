"""Provision one already-approved UIF workspace-write original as enrolled Control.

The shared grant grants provider access, not repository paths or Linear
writes. The workspace path decision is a separate protected Control input.
This action sends only through the existing Native prepare socket and fixed
authority grant caller; it never runs a model, claims work or reuses an
occupied checkout. Mount the action only under the enrolled Control owner.
"""

from dataclasses import dataclass, replace
import os
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import Hold, digest, require
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinaryIssue, CurrentOrdinarySource
from .stokowski_cloudflare.ordinary_admission_reconcile import WorkspaceAbsent
from .stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant, FixedOrdinaryGrantCaller, StandingFirstOrdinaryGrantCaller
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _ADMISSION, _notify
from .stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryWorkspace
from .stokowski_cloudflare.ordinary_workspace_transport import bind_native_workspace_read_client
from .stokowski_native_author_receipt import _approved_paths
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission

_PROJECT = "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
_REPO = "1447590493"


@dataclass(frozen=True)
class ReviewedWritableControlPlan:
    """Existing protected owner evidence for exact checkout, grant, and path policy."""

    checkout: ReviewedOrdinaryWorkspace
    grant: FirstOrdinaryGrant
    approved_paths: tuple[str, ...]

    def proof(self):
        return {
            "schema": "uif.reviewed-writable-control-plan/1",
            "prepared_checkout_sha256": self.checkout.approved_workspace_sha256,
            "grant_original_sha256": digest(self.grant.body()),
            "workspace_write_paths": self.approved_paths,
        }


def bind_control_writable_provision(*, control_uid, native_prepare, native_workspace, release_sha256,
                                    installation_sha256, workspace_root, read_approved_plan,
                                    pin_approved_plan, observe_issue, observe_source,
                                    grant_caller_for, observe_only=False, normal_delivery=False):
    """One source action for the already-mounted Control host.

    read_approved_plan and pin_approved_plan resolve the protected reviewed
    plan and its independently retained digest; neither takes raw paths or an
    approval from a caller. observe_issue/source are the enrolled exact
    Native+authority and canonical standing source readers. grant_caller_for
    resolves this approved original's existing private grant journal and fixed
    Control transport. A retained grant receipt may be re-observed, but an
    uncertain send is never replaced with a new grant. With observe_only, the
    enrolled caller factory must resolve an existing journal without writes;
    neither preparation nor grant issuance is invoked, even on absence.
    """
    release = pinned_sha(release_sha256)
    installation = pinned_sha(installation_sha256)
    require(
        type(observe_only) is bool and type(normal_delivery) is bool and type(control_uid) is int and control_uid > 0
        and type(native_prepare) is OwnerEndpoint and type(native_workspace) is OwnerEndpoint
        and native_prepare.uid == native_workspace.uid != control_uid
        and native_prepare.path != native_workspace.path
        and isinstance(workspace_root, Path) and workspace_root.is_absolute()
        and ".." not in workspace_root.parts
        and all(callable(action) for action in (
            read_approved_plan, pin_approved_plan, observe_issue, observe_source, grant_caller_for,
        )),
        "writable_control_provision_binding",
    )
    read_native_workspace = bind_native_workspace_read_client(
        endpoint=native_workspace, control_uid=control_uid, release_sha256=release,
    )

    def verify(hint, approved):
        require(
            type(approved) is ReviewedWritableControlPlan
            and type(approved.checkout) is ReviewedOrdinaryWorkspace
            and type(approved.grant) is FirstOrdinaryGrant
            and type(approved.approved_paths) is tuple
            and _approved_paths(approved.approved_paths) == approved.approved_paths
            and digest(approved.proof()) == pin_approved_plan(hint),
            "writable_control_approved_plan",
        )
        checkout, grant = approved.checkout, approved.grant
        plan, assignment = checkout.plan, checkout.plan.attempt
        require(
            hint.project == plan.project == "UIF" and plan.stage == "investigate"
            and digest(checkout.preimage()) == checkout.approved_workspace_sha256
            and hint.issue_id == assignment.scope.key.issue_id
            and hint.scope_sha256 == assignment.scope_sha256
            and assignment.scope.repository_id == _REPO and assignment.scope.key.project_id == _PROJECT
            and assignment.source.repository == "maldous/uif" and assignment.source.branch == "develop"
            and assignment.previous is None and assignment.first_intent_sha256 is None
            and assignment.expected_grant_sha256 in (None, digest(grant.body()["grant"]))
            and (grant.scope, grant.source, grant.reconstruction_sha256, (grant.attempt_id,))
            == (assignment.scope, assignment.source, assignment.reconstruction_sha256, assignment.attempts),
            "writable_control_original_scope",
        )
        issue = observe_issue(hint)
        source = observe_source(assignment.source)
        require(
            type(issue) is CurrentOrdinaryIssue and type(source) is CurrentOrdinarySource
            and (issue.project, issue.scope, issue.issue_identifier, issue.scope_sha256,
                 issue.coordinator_epoch, issue.installation_sha256)
            == ("UIF", assignment.scope, plan.issue_identifier, assignment.scope_sha256,
                assignment.expected_coordinator_epoch, installation)
            and issue.eligible is True and issue.claim_disposition == "claim_absent"
            and source.source == assignment.source and source.current_develop == assignment.source.base
            and (source.bundle, source.bundle_sha256) == (checkout.bundle, checkout.bundle_sha256),
            "writable_control_issue_or_source_changed",
        )
        return assignment

    def provision(hint, reviewed=None):
        require(os.geteuid() == control_uid and type(hint) is OrdinaryAdmissionCandidate,
                "writable_control_provision_owner")
        approved = read_approved_plan(hint)
        if reviewed is not None:
            require(observe_only and reviewed == approved, "writable_control_original_plan_changed")
        assignment = verify(hint, approved)
        checkout = approved.checkout
        receipt = read_native_workspace(hint, checkout)
        if type(receipt) is WorkspaceAbsent and not observe_only:
            require(receipt == WorkspaceAbsent(hint, checkout.approved_workspace_sha256),
                    "writable_control_workspace_absence")
            try:
                _notify(native_prepare, release, _ADMISSION, hint, 50)
            except (Hold, OSError, RuntimeError, TimeoutError):
                pass  # Even a lost ACK is not proof that placement did not happen.
            receipt = read_native_workspace(hint, checkout)
        require(type(receipt) is dict and receipt.keys() == {"workspace", "workspace_receipt_sha256"}
                and type(receipt["workspace"]) is dict
                and digest(receipt["workspace"]) == receipt["workspace_receipt_sha256"],
                "writable_control_workspace_unresolved")
        placement = receipt["workspace"]
        target = workspace_root / checkout.plan.issue_identifier
        require(
            placement.keys() == {"path", "device", "inode", "git_config_sha256", "prepared_tree_sha256"}
            and placement["path"] == str(target)
            and all(type(placement[key]) is int and placement[key] > 0 for key in ("device", "inode")),
            "writable_control_workspace_identity",
        )
        pinned_sha(placement["git_config_sha256"])
        pinned_sha(placement["prepared_tree_sha256"])
        require(read_approved_plan(hint) == approved and verify(hint, approved) == assignment,
                "writable_control_decision_changed")
        caller = grant_caller_for(hint, approved)
        require(type(caller) is (StandingFirstOrdinaryGrantCaller if normal_delivery else FixedOrdinaryGrantCaller),
                "writable_control_enrolled_grant_caller")
        grant = approved.grant
        caller.verify_enrolled_project("UIF", grant.scope, grant.source, assignment.expected_coordinator_epoch)
        grant_sha = digest(grant.body()["grant"])
        if not observe_only:
            require(caller(grant) == {"grant_sha256": grant_sha}, "writable_control_grant_readback")
        require(caller.observe_retained(request_id=grant.request_id, expected_grant_sha256=grant_sha)
                == {"grant_sha256": grant_sha}, "writable_control_grant_readback")
        require(read_approved_plan(hint) == approved
                and verify(hint, approved) == assignment
                and read_native_workspace(hint, checkout) == receipt,
                "writable_control_post_grant_changed")
        return WritableNativeAuthorAdmission(
            "UIF", checkout.plan.issue_identifier, replace(assignment, expected_grant_sha256=grant_sha),
            target, (placement["device"], placement["inode"]), approved.approved_paths,
            receipt["workspace_receipt_sha256"],
        )

    return provision
