"""Prepare an exact writable-plan review artifact without consulting live intake."""
from dataclasses import asdict, replace
from pathlib import Path

from .effect_authority import Scope, pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_admission_evidence import (
    ApprovedOrdinaryAdmission, CurrentOrdinarySource,
)
from .stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant
from .stokowski_cloudflare.ordinary_provisioning import OrdinaryPlan
from .stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryWorkspace
from .stokowski_cloudflare.remote_authority import NativeAssignment
from .stokowski_control_writable_provision import ReviewedWritableControlPlan
from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from .stokowski_native_author_receipt import _approved_paths


def render_foo_prelaunch_plan(*, config, hint, scope, identifier, approved_paths, source,
                              worker_session, coordinator_epoch, valid_until, now):
    """Return a review artifact, not approval, eligibility, placement or a grant.

    Planning deliberately does not ask whether the scheduler has a free slot
    or whether intake is paused. The resulting digest must be reviewed and
    separately retained by the elected approval owner before publication.
    Control still rereads live issue eligibility, claim and source before any
    effect. Nothing here writes authority state or prepares a worktree.
    """
    require(type(config) is FooNormalOwnerConfiguration
            and type(hint) is OrdinaryAdmissionCandidate and hint.project == "UIF"
            and type(scope) is Scope and scope.key.issue_id == hint.issue_id
            and scope.key.project_id == "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
            and scope.repository_id == "1447590493"
            and type(source) is CurrentOrdinarySource
            and (source.source.repository, source.source.branch, source.source.head, source.current_develop)
                == ("maldous/uif", "develop", source.source.base, source.source.base)
            and isinstance(source.bundle, Path) and source.bundle.is_absolute()
            and type(approved_paths) is tuple and bool(approved_paths)
            and type(coordinator_epoch) is int and coordinator_epoch > 0
            and type(now) is int and type(valid_until) is int and now < valid_until <= now + 7200,
            "foo_prelaunch_plan_scope")
    paths = _approved_paths(approved_paths)
    require(paths == approved_paths, "foo_prelaunch_plan_paths")
    formation = {"schema": "uif.foo-prelaunch-plan-formation/1", "issue": asdict(scope),
                 "scope_sha256": pinned_sha(hint.scope_sha256), "source": asdict(source.source),
                 "bundle_sha256": pinned_sha(source.bundle_sha256), "approved_paths": list(paths),
                 "release_sha256": config.release_sha256, "installation_sha256": config.installation_sha256,
                 "coordinator_epoch": coordinator_epoch, "worker_session": worker_session,
                 "valid_until": valid_until}
    reconstruction = digest(formation)
    # Identical reviewed inputs render the identical original. A newly selected
    # source or a changed scope requires a different review, not a retry write.
    attempt = digest({"formation": reconstruction, "stage": "investigate"})
    assignment = NativeAssignment(scope, source.source, reconstruction, hint.scope_sha256,
                                  coordinator_epoch, (attempt,))
    plan = OrdinaryPlan("UIF", identifier, "investigate", assignment)
    checkout = ReviewedOrdinaryWorkspace(plan, source.bundle, source.bundle_sha256, "0"*64)
    checkout = replace(checkout, approved_workspace_sha256=digest(checkout.preimage()))
    grant = FirstOrdinaryGrant("prelaunch-" + attempt, scope, source.source, worker_session,
                               attempt, reconstruction, valid_until, reconstruction, 256*1024)
    reviewed = ReviewedWritableControlPlan(checkout, grant, paths)
    ordinary = ApprovedOrdinaryAdmission(plan, grant, config.workspace_root,
                                         checkout.approved_workspace_sha256, config.installation_sha256)
    envelope = {"schema": "uif.foo-writable-author-policy/1", "installation_sha256": config.installation_sha256,
                "entries": [{"ordinary": asdict(ordinary) | {"workspace_root": str(config.workspace_root)},
                             "approved_paths": list(paths), "decision_sha256": digest(reviewed.proof())}]}
    return {"schema": "uif.foo-unapproved-plan-proposal/1", "formation": formation,
            "proposed_policy_sha256": digest(envelope), "policy": envelope}
