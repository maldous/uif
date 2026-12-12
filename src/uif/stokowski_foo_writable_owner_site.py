"""Assemble the writable plan with Foo's existing enrolled owner sockets.

Keep the explicit Author decision separate from ordinary standing intake.
No model, claim, gate or workspace is created at binding time.
"""

import os
from pathlib import Path
import stat
from types import MappingProxyType

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.native_composition import _handoff_directory
from .stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial, _transport
from .stokowski_cloudflare.ordinary_grant_caller import FixedOrdinaryGrantCaller, StandingFirstOrdinaryGrantCaller
from .stokowski_cloudflare.ordinary_owner_dispatch import mount_workspace_intake, mount_workspace_observer
from .stokowski_cloudflare.ordinary_owner_transport import _ADMISSION, owner_ingress
from .stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryWorkspace
from .stokowski_cloudflare.ordinary_workspace_transport import bind_native_workspace_read_ingress
from .stokowski_cloudflare.ordinary_native_evidence_transport import bind_native_publisher_source_ingress
from .stokowski_control_writable_provision import (
    ReviewedWritableControlPlan, bind_control_writable_provision,
)
from .stokowski_foo_writable_policy import (
    bind_foo_writable_admission_leaves, bind_foo_writable_admission_reader,
    select_foo_writable_candidates, select_foo_writable_policy,
    validate_foo_writable_output_root,
)

_PROJECT = "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
_REPO = "1447590493"


def bind_enrolled_foo_writable_control(*, material, read_approved_plan, pin_approved_plan,
                                       observe_issue, observe_source, observe_only=False, normal_delivery=False):
    """Use Control's selected authority transport and same-original journal.

    Retained grant journals are separate from root-owned workspace admission
    leaves. The latter are still published by their authorized installer,
    never by the Control Unix peer or this action. Observe-only mode opens
    the already-existing private journal and never creates it.
    """
    require(type(material) is FooControlMaterial and "UIF" in material.workspace_roots
            and type(observe_only) is bool and type(normal_delivery) is bool,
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
            if not observe_only:
                try:
                    os.mkdir(name, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            opened = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            try:
                info = os.fstat(opened)
                require(info.st_uid == material.control_uid and stat.S_IMODE(info.st_mode) == 0o700,
                        "writable_foo_control_journal_custody")
                if not observe_only:
                    os.fsync(fd)
            finally:
                os.close(opened)
        caller_type=StandingFirstOrdinaryGrantCaller if normal_delivery else FixedOrdinaryGrantCaller
        return caller_type(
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
        grant_caller_for=grant_caller_for, observe_only=observe_only,
        **({"normal_delivery":True} if normal_delivery else {}),
    )


def bind_enrolled_foo_writable_workspace_ports(*, native_uid, control_uid, release_sha256,
                                               journal_root, workspace_roots, read_author_plan,
                                               pin_author_plan, ordinary_resolve, evidence_ingress=None,
                                               root_publisher_read=False, publisher_source=None, root_publisher_evidence=None):
    """Use the existing Native prepare/read protocol and preserve ordinary callers.

    The launcher replaces only its workspace and workspace-read handlers with
    these functions and preserves the normal evidence ingress. A missing
    independently mounted explicit Author plan leaves the ordinary resolver
    intact. An invalid Author plan may never fall through to standing intake.
    """
    roots = dict(workspace_roots)
    require(
        "UIF" in roots and isinstance(journal_root, Path) and journal_root.is_absolute()
        and type(root_publisher_read) is bool
        and (publisher_source is None or root_publisher_read and callable(publisher_source))
        and (root_publisher_evidence is None or root_publisher_read and callable(publisher_source)
             and callable(root_publisher_evidence))
        and all(callable(port) for port in (read_author_plan, pin_author_plan, ordinary_resolve)),
        "writable_foo_workspace_mount",
    )

    def resolve_reviewed(hint, *, ordinary_fallback=True):
        approved = read_author_plan(hint) if hint.project == "UIF" else None
        if approved is None:
            require(ordinary_fallback, "foo_publisher_workspace_approved_plan")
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
                  resolve_reviewed=resolve_reviewed)
    observe = mount_workspace_observer(root=journal_root, workspace_roots=roots, classify_absence=True,
                  resolve_reviewed=resolve_reviewed)
    control_read = bind_native_workspace_read_ingress(
        native_uid=native_uid, control_uid=control_uid, release_sha256=release_sha256,
        resolve_reviewed=resolve_reviewed, observe_native=observe, evidence_ingress=evidence_ingress)
    read = control_read
    if root_publisher_read:
        import socket
        import struct

        def publisher_resolve(hint):
            require(hint.project == "UIF" and read_author_plan(hint) is not None,
                    "foo_publisher_workspace_approved_plan")
            return resolve_reviewed(hint, ordinary_fallback=False)

        publisher_observe = mount_workspace_observer(root=journal_root, workspace_roots=roots,
            classify_absence=True, resolve_reviewed=publisher_resolve)
        def read_root_evidence(connection, raw, record):
            if root_publisher_evidence is not None:
                return root_publisher_evidence(connection, raw, record, publisher_source)
            return publisher_source(connection, raw, record)
        publisher_read = bind_native_workspace_read_ingress(
            native_uid=native_uid, control_uid=0, release_sha256=release_sha256,
            resolve_reviewed=publisher_resolve, observe_native=publisher_observe,
            evidence_ingress=read_root_evidence if publisher_source is not None else None)

        def read(connection):
            with connection:
                _, uid, _ = struct.unpack("iII", connection.getsockopt(socket.SOL_SOCKET,
                    socket.SO_PEERCRED, struct.calcsize("iII")))
                return (publisher_read if uid == 0 else control_read)(connection)

    return MappingProxyType({
        "workspace": owner_ingress(kind=_ADMISSION, native_uid=control_uid,
            release_sha256=release_sha256, receive=prepare),
        "workspace-read": read,
    })


def bind_foo_writable_site_policy(*, policy_path, policy_sha256, installation_sha256,
                                  workspace_root, observe_source, issue_policies=None):
    """Compose one pinned policy into the existing Control, Native and installer ports.

    Call this separately in each enrolled process with the same installation,
    workspace root and policy digests. The process keeps its own authority
    callbacks and privileges. Binding neither reads policy entries nor performs
    an issue operation; callers explicitly select the port for their role.
    """
    installation = pinned_sha(installation_sha256)
    policy = select_foo_writable_policy(
        policy_path=policy_path, policy_sha256=policy_sha256,
        installation_sha256=installation, workspace_root=workspace_root,
        observe_source=observe_source, issue_policies=issue_policies,
    )

    def control(*, material, observe_issue, observe_only=False, normal_delivery=False):
        require(type(material) is FooControlMaterial
                and material.installation_sha256 == installation
                and material.workspace_roots.get("UIF") == workspace_root,
                "writable_foo_site_control_scope")
        return bind_enrolled_foo_writable_control(
            material=material, read_approved_plan=policy.read_plan,
            pin_approved_plan=policy.read_pin, observe_issue=observe_issue,
            observe_source=observe_source, observe_only=observe_only,
            **({"normal_delivery":True} if normal_delivery else {}),
        )

    def native(*, native_uid, control_uid, release_sha256, journal_root,
               workspace_roots, ordinary_resolve, evidence_ingress=None, root_publisher_read=False,
               root_publisher_evidence=None):
        require(workspace_roots.get("UIF") == workspace_root and type(root_publisher_read) is bool,
                "writable_foo_site_native_scope")
        return bind_enrolled_foo_writable_workspace_ports(
            native_uid=native_uid, control_uid=control_uid, release_sha256=release_sha256,
            journal_root=journal_root, workspace_roots=workspace_roots,
            read_author_plan=policy.read_plan, pin_author_plan=policy.read_pin,
            ordinary_resolve=ordinary_resolve, evidence_ingress=evidence_ingress,
            **({"root_publisher_read": True, "root_publisher_evidence":root_publisher_evidence, "publisher_source":
                bind_native_publisher_source_ingress(native_uid=native_uid,
                    release_sha256=release_sha256, observe_source=observe_source)}
               if root_publisher_read else {}),
        )

    def installer(*, root, native_uid, read_control_original, observe_native_placement):
        validate_foo_writable_output_root(issue_policies, root)
        return bind_foo_writable_admission_leaves(
            root=root, installation_sha256=installation, workspace_root=workspace_root,
            native_uid=native_uid, policy=policy, read_control_original=read_control_original,
            observe_native_placement=observe_native_placement,
        )

    def continuation(*, delivery_policy_path=None, delivery_policy_sha256=None, admission_root, native_uid,
                     delivery_policy_root=None, resolve_delivery_policy_pin=None):
        from .stokowski_control_normal_delivery import (
            bind_normal_delivery_plan_reader, bind_per_issue_normal_delivery_plan_reader,
        )

        validate_foo_writable_output_root(issue_policies, admission_root)
        read_admission = bind_foo_writable_admission_reader(
            root=admission_root, installation_sha256=installation,
            workspace_root=workspace_root, native_uid=native_uid, policy=policy,
        )
        if delivery_policy_root is not None or resolve_delivery_policy_pin is not None:
            require(delivery_policy_path is None and delivery_policy_sha256 is None,
                    "writable_foo_site_delivery_policy_scope")
            return bind_per_issue_normal_delivery_plan_reader(
                policy_root=delivery_policy_root, resolve_policy_pin=resolve_delivery_policy_pin,
                installation_sha256=installation, read_writable_plan=policy.read_plan,
                read_admission=read_admission,
            )
        return bind_normal_delivery_plan_reader(
            policy_path=delivery_policy_path, policy_sha256=delivery_policy_sha256,
            installation_sha256=installation, read_writable_plan=policy.read_plan,
            read_admission=read_admission,
        )

    def normal_control(*, material, delivery_policy_root, resolve_delivery_policy_pin,
                       admission_root, native_uid, observe_candidate, clock,
                       read_retained_plan, pin_retained_plan, observe_retained_source):
        from .stokowski_control_normal_delivery import bind_enrolled_foo_normal_delivery_control

        require(issue_policies is not None and type(material) is FooControlMaterial
                and material.installation_sha256 == installation
                and material.workspace_roots.get("UIF") == workspace_root
                and all(callable(port) for port in
                        (read_retained_plan, pin_retained_plan, observe_retained_source)),
                "writable_foo_site_normal_control_scope")
        fresh, pin_fresh = continuation(delivery_policy_root=delivery_policy_root,
                                        resolve_delivery_policy_pin=resolve_delivery_policy_pin,
                                        admission_root=admission_root, native_uid=native_uid)

        return bind_enrolled_foo_normal_delivery_control(
            material=material, read_approved_plan=fresh, pin_approved_plan=pin_fresh,
            observe_candidate=observe_candidate, observe_source=observe_source, clock=clock,
            read_retained_plan=read_retained_plan, pin_retained_plan=pin_retained_plan,
            observe_retained_source=observe_retained_source,
        )

    return MappingProxyType({
        "control": control, "native": native, "installer": installer,
        "publisher": installer, "continuation": continuation, "normal_control": normal_control,
        "read_issue_hint": policy.read_hint,
        "read_writable_plan": policy.read_plan,
        "select_fresh_candidates": lambda hints: select_foo_writable_candidates(policy, hints),
    })
