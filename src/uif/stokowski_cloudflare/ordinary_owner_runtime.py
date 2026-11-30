"""Compose protected owner events with existing listeners and owner actions."""
from functools import partial
import os
import re
import socket

from ..effect_authority import pinned_sha
from ..handoff_store import require
from .ordinary_admission_evidence import OrdinaryAdmissionEvidence
from .ordinary_review_evidence import resolve_ordinary_review
from .ordinary_owner_dispatch import (
    mount_completion_intake, mount_provisioning_intake, mount_workspace_intake, mount_workspace_observer,
)
from .ordinary_owner_transport import (
    OwnerEndpoint, _ADMISSION, _COMPLETION, native_owner_ports, owner_ingress,
)


def render_native_client_member(*, unit, stage, release_binding_sha256, admission, completion):
    """Render the exact pinned client member from the reviewed owner record.

    The binding digest identifies the already approved owner/source/roster
    record, not an archive digest that would include this generated member.
    No private source, credentials or role-side actions enter the launcher.
    """
    require(type(unit) is str and re.fullmatch(r'[A-Za-z0-9_.@-]+\.service', unit)
            and type(stage) is str and re.fullmatch(r'[a-z0-9][a-z0-9.-]{1,90}', stage)
            and type(admission) is type(completion) is OwnerEndpoint
            and admission.path != completion.path, 'ordinary_owner_runtime_release_binding')
    release = pinned_sha(release_binding_sha256)
    rendered = f'''"""Generated from the reviewed standing owner binding."""
from pathlib import Path
from uif.handoff_store import require
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, native_owner_ports

def build_ports(*, unit, stage):
    require((unit, stage) == ({unit!r}, {stage!r}), "ordinary_owner_runtime_release_binding")
    return native_owner_ports(admission=OwnerEndpoint(Path({str(admission.path)!r}), {admission.uid!r}),
        completion=OwnerEndpoint(Path({str(completion.path)!r}), {completion.uid!r}),
        release_sha256={release!r})
'''.encode()
    compile(rendered, 'ordinary_owner_ports.py', 'exec')
    return rendered


def bind_native_workspace(*, release_binding_sha256, requesting_uid, root,
                          workspace_roots, resolve_reviewed_workspace):
    """In the workspace custodian runtime, not the scheduler or Control."""
    action = mount_workspace_intake(root=root, workspace_roots=workspace_roots,
                                   resolve_reviewed=resolve_reviewed_workspace)
    return owner_ingress(kind=_ADMISSION, native_uid=requesting_uid,
                         release_sha256=release_binding_sha256, receive=action)


def bind_control_admission(*, release_binding_sha256, native_uid, root, workspace_roots,
                           workspace_uid, identity, transport, control_identity,
                           installation_sha256, resolve_reviewed_provisioning):
    """In Control, consume authenticated workspace evidence and the approved source."""
    action = mount_provisioning_intake(root=root, workspace_roots=workspace_roots,
        workspace_uid=workspace_uid, identity=identity, transport=transport,
        control_identity=control_identity, installation_sha256=installation_sha256,
        resolve_reviewed=resolve_reviewed_provisioning)
    return owner_ingress(kind=_ADMISSION, native_uid=native_uid,
                         release_sha256=release_binding_sha256, receive=action)


def bind_control_completion(*, release_binding_sha256, native_uid, root, projects, transport,
                            control_identity, installation_sha256, resolve_reviewed_result):
    """In Control, accept an independently reviewed exact result, not a native verdict."""
    action = mount_completion_intake(root=root, transport=transport, control_identity=control_identity,
        installation_sha256=installation_sha256, projects=projects, resolve_reviewed=resolve_reviewed_result)
    return owner_ingress(kind=_COMPLETION, native_uid=native_uid,
                         release_sha256=release_binding_sha256, receive=action)


def bind_evidenced_workspace(*, evidence, **binding):
    require(type(evidence) is OrdinaryAdmissionEvidence, 'ordinary_owner_runtime_evidence_binding')
    return bind_native_workspace(resolve_reviewed_workspace=evidence.workspace, **binding)


def bind_evidenced_workspace_observer(*, evidence, root, workspace_roots):
    require(type(evidence) is OrdinaryAdmissionEvidence, 'ordinary_owner_runtime_evidence_binding')
    return mount_workspace_observer(root=root, workspace_roots=workspace_roots,
                                    resolve_reviewed=evidence.workspace)


def bind_evidenced_admission(*, evidence, **binding):
    require(type(evidence) is OrdinaryAdmissionEvidence, 'ordinary_owner_runtime_evidence_binding')
    return bind_control_admission(resolve_reviewed_provisioning=evidence.provisioning, **binding)


def bind_evidenced_completion(*, resolve_current, resolve_approval, reviewer_identity, **binding):
    require(callable(resolve_current) and callable(resolve_approval),
            'ordinary_owner_runtime_evidence_binding')
    resolve = partial(resolve_ordinary_review, resolve_current=resolve_current,
                      resolve_approval=resolve_approval, reviewer_identity=reviewer_identity)
    return bind_control_completion(resolve_reviewed_result=resolve, **binding)


def serve_inherited_connection(ingress, fd=0):
    """Use one already accepted Unix socket supplied by the owner runtime."""
    require(callable(ingress) and type(fd) is int and fd >= 0, 'ordinary_owner_runtime_ingress')
    duplicate = os.dup(fd)
    try:
        connection = socket.socket(fileno=duplicate)
    except BaseException:
        os.close(duplicate)
        raise
    with connection:
        return ingress(connection)
