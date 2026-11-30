"""Once-mounted owner-side routing to the existing per-original journals."""
from dataclasses import asdict
import os
import stat
from pathlib import Path

from ..handoff_store import digest, require
from .native_composition import _handoff_directory
from .ordinary_completion_caller import FixedOrdinaryCompletionCaller, ReviewedOrdinaryCompletion
from .ordinary_grant_caller import FixedOrdinaryGrantCaller
from .ordinary_provisioning import OrdinaryProvisioner
from .ordinary_provisioning_caller import (
    FixedOrdinaryProvisioningCaller, FixedOrdinaryWorkspaceCaller,
    ReviewedOrdinaryProvisioning, ReviewedOrdinaryWorkspace, _retain,
)


class _OwnerDispatch:
    """Select a fixed action only through this role's trusted installed resolver."""

    def __init__(self, root, resolve, action, resolve_key):
        require(isinstance(root, Path) and root.is_absolute()
                and '..' not in root.parts and callable(resolve), 'ordinary_dispatch_mount')
        self._root = root
        self._resolve = resolve
        self._action = action
        self._resolve_key = resolve_key

    def __call__(self):
        # Resolve once: never choose another input on an unknown outcome.
        reviewed = self._resolve()
        key, preimage = self._resolve_key(reviewed)
        segment = digest(key)
        require(self._root == self._root.resolve(strict=True), 'ordinary_dispatch_root')
        def identity(info):
            # Siblings may create other originals concurrently; link count is
            # not part of the identity of this intentionally mutable root.
            return info.st_dev, info.st_ino, info.st_uid, info.st_mode
        root_fd = os.open(self._root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            before = os.fstat(root_fd)
            require(stat.S_IMODE(before.st_mode) == 0o700 and before.st_uid == os.geteuid()
                    and identity(before) == identity(self._root.lstat()), 'ordinary_dispatch_root')
            try:
                os.mkdir(segment, mode=0o700, dir_fd=root_fd)
            except FileExistsError:
                pass
            with _handoff_directory(self._root / segment) as directory_fd:
                _retain(directory_fd, 'ordinary-dispatch.original',
                        {'key': key, 'preimage_sha256': digest(preimage)})
            os.fsync(root_fd)
            require(identity(before) == identity(self._root.lstat()), 'ordinary_dispatch_root_changed')
            return self._action(self._root / segment, lambda: reviewed)()
        finally:
            os.close(root_fd)


def _plan_key(stage, plan):
    # Do not key on source/approval bytes: a changed preimage under the same
    # issue+attempt must meet the original journal's refusal, not another directory.
    return {'stage': stage, 'scope': asdict(plan.attempt.scope),
            'attempt': plan.attempt.attempts[0]}


def mount_workspace_owner(*, root, workspace_roots, resolve_reviewed):
    roots = dict(workspace_roots)

    def key(inputs):
        require(type(inputs) is ReviewedOrdinaryWorkspace and inputs.plan.project in roots
                and digest(inputs.preimage()) == inputs.approved_workspace_sha256,
                'ordinary_dispatch_workspace')
        return _plan_key('workspace', inputs.plan), inputs.preimage()

    return _OwnerDispatch(root, resolve_reviewed, lambda directory, resolve:
        FixedOrdinaryWorkspaceCaller(original_directory=directory, workspace_roots=roots,
                                     resolve_verified_workspace=resolve), key)


def mount_provisioning_owner(*, root, workspace_roots, workspace_uid, identity,
                              transport, control_identity, installation_sha256, resolve_reviewed):
    roots = dict(workspace_roots)

    def key(inputs):
        require(type(inputs) is ReviewedOrdinaryProvisioning and inputs.plan.project in roots,
                'ordinary_dispatch_provisioning')
        original, _ = inputs.verified()
        return _plan_key('provision', inputs.plan), original

    def action(directory, resolve):
        caller = FixedOrdinaryGrantCaller(transport, control_identity=control_identity,
            installation_sha256=installation_sha256, original_directory=directory)
        writer = OrdinaryProvisioner(caller, identity=identity,
            installation_sha256=installation_sha256, workspace_roots=roots, workspace_uid=workspace_uid)
        return FixedOrdinaryProvisioningCaller(writer, original_directory=directory,
                                               resolve_verified_provisioning=resolve)

    return _OwnerDispatch(root, resolve_reviewed, action, key)


def mount_completion_owner(*, root, transport, control_identity,
                           installation_sha256, resolve_reviewed):
    def key(inputs):
        require(type(inputs) is ReviewedOrdinaryCompletion, 'ordinary_dispatch_completion')
        body, _ = inputs.request()
        return ({'stage': 'completion', 'scope': asdict(inputs.fence.scope),
                 'original': inputs.claim_request_id, 'attempt': inputs.attempt_id}, body)

    return _OwnerDispatch(root, resolve_reviewed, lambda directory, resolve:
        FixedOrdinaryCompletionCaller(transport, control_identity=control_identity,
            installation_sha256=installation_sha256, original_directory=directory,
            resolve_reviewed_original=resolve), key)
