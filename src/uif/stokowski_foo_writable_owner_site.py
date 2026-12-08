"""Assemble the writable plan with Foo's existing enrolled owner sockets.

Keep the explicit Author decision separate from ordinary standing intake.
No model, claim, gate or workspace is created at binding time.
"""

import os
from pathlib import Path
import stat
from types import MappingProxyType

from .handoff_store import digest, require
from .stokowski_cloudflare.native_composition import _handoff_directory
from .stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial, _transport
from .stokowski_cloudflare.ordinary_grant_caller import FixedOrdinaryGrantCaller
from .stokowski_cloudflare.ordinary_owner_dispatch import mount_workspace_intake, mount_workspace_observer
from .stokowski_cloudflare.ordinary_owner_transport import _ADMISSION, owner_ingress
from .stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryWorkspace
from .stokowski_cloudflare.ordinary_workspace_transport import bind_native_workspace_read_ingress
from .stokowski_control_writable_provision import (
    ReviewedWritableControlPlan, bind_control_writable_provision,
)

_PROJECT = "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
_REPO = "1447590493"


def bind_enrolled_foo_writable_control(*, material, read_approved_plan, pin_approved_plan,
                                       observe_issue, observe_source):
    """Use Control's selected authority transport and same-original journal.

    Retained grant journals are separate from root-owned workspace admission
    leaves. The latter are still published by their authorized installer,
    never by the Control Unix peer or this action.
    """
    require(type(material) is FooControlMaterial and "UIF" in material.workspace_roots,
            "writable_foo_control_material")
    transport = _transport(material)
    root = material.decision_root

    def grant_caller_for(hint, approved):
        require(
            os.geteuid() == material.control_uid
            and type(approved) is ReviewedWritableControlPlan
            and hint.issue_id == approved.checkout.plan.attempt.scope.key.issue_id,
            "writable_foo_control_journal_scope",
        )
        # Immutable grant identity, not a user-controlled file or directory.
        name = "author-grant-" + digest({
            "installation": material.installation_sha256,
            "body": approved.grant.body(),
        })
        with _handoff_directory(root) as fd:
            try:
                os.mkdir(name, mode=0o700, dir_fd=fd)
            except FileExistsError:
                pass
            opened = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            try:
                info = os.fstat(opened)
                require(info.st_uid == material.control_uid and stat.S_IMODE(info.st_mode) == 0o700,
                        "writable_foo_control_journal_custody")
                os.fsync(fd)
            finally:
                os.close(opened)
        return FixedOrdinaryGrantCaller(
            transport, control_identity=material.control_identity,
            installation_sha256=material.installation_sha256, original_directory=root / name,
        )

    return bind_control_writable_provision(
        control_uid=material.control_uid,
        native_prepare=material.native_prepare_endpoint,
        native_workspace=material.native_workspace_endpoint,
        release_sha256=material.release_binding_sha256,
        installation_sha256=material.installation_sha256,
        workspace_root=material.workspace_roots["UIF"],
        read_approved_plan=read_approved_plan, pin_approved_plan=pin_approved_plan,
        observe_issue=observe_issue, observe_source=observe_source,
        grant_caller_for=grant_caller_for,
    )


def bind_enrolled_foo_writable_workspace_ports(*, native_uid, control_uid, release_sha256,
                                               journal_root, workspace_roots, read_author_plan,
                                               pin_author_plan, ordinary_resolve, evidence_ingress=None):
    """Use the existing Native prepare/read protocol and preserve ordinary callers.

    The launcher replaces only its workspace and workspace-read handlers with
    these functions and preserves the normal evidence ingress. A missing
    independently mounted explicit Author plan leaves the ordinary resolver
    intact. An invalid Author plan may never fall through to standing intake.
    """
    roots = dict(workspace_roots)
    require(
        "UIF" in roots and isinstance(journal_root, Path) and journal_root.is_absolute()
        and all(callable(port) for port in (read_author_plan, pin_author_plan, ordinary_resolve)),
        "writable_foo_workspace_mount",
    )

    def resolve_reviewed(hint):
        approved = read_author_plan(hint) if hint.project == "UIF" else None
        if approved is None:
            return ordinary_resolve(hint)
        require(type(approved) is ReviewedWritableControlPlan
                and type(approved.checkout) is ReviewedOrdinaryWorkspace
                and digest(approved.proof()) == pin_author_plan(hint),
                "writable_foo_workspace_approved_plan")
        checkout = approved.checkout
        plan, assignment = checkout.plan, checkout.plan.attempt
        require(
            plan.project == hint.project == "UIF" and plan.stage == "investigate"
            and assignment.scope.key.project_id == _PROJECT
            and assignment.scope.repository_id == _REPO
            and assignment.source.repository == "maldous/uif" and assignment.source.branch == "develop"
            and assignment.scope.key.issue_id == hint.issue_id and assignment.scope_sha256 == hint.scope_sha256
            and digest(checkout.preimage()) == checkout.approved_workspace_sha256
            and (approved.grant.scope, approved.grant.source, approved.grant.reconstruction_sha256,
                 (approved.grant.attempt_id,)) ==
                (assignment.scope, assignment.source, assignment.reconstruction_sha256, assignment.attempts),
            "writable_foo_workspace_original_scope",
        )
        return checkout

    prepare = mount_workspace_intake(root=journal_root, workspace_roots=roots,
                  resolve_reviewed_workspace=resolve_reviewed)
    observe = mount_workspace_observer(root=journal_root, workspace_roots=roots, classify_absence=True,
                  resolve_reviewed_workspace=resolve_reviewed)
    return MappingProxyType({
        "workspace": owner_ingress(kind=_ADMISSION, native_uid=control_uid,
            release_sha256=release_sha256, receive=prepare),
        "workspace-read": bind_native_workspace_read_ingress(
            native_uid=native_uid, control_uid=control_uid, release_sha256=release_sha256,
            resolve_reviewed=resolve_reviewed, observe_native=observe, evidence_ingress=evidence_ingress),
    })
