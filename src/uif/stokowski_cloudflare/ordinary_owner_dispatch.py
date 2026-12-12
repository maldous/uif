"""Once-mounted owner-side routing to the existing per-original journals."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import os
import stat
from pathlib import Path

from ..effect_authority import ClaimFence, Scope, pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import token
from ..shared_issue_coordinator import _fence
from ..stokowski_foo_retirement_fence import shared_retirement_fence
from .native_composition import _handoff_directory, _retained_handoff_bytes
from .ordinary_completion_caller import (
    FixedOrdinaryCompletionCaller, ReviewedOrdinaryCompletion, _LIMIT, _NAME,
)
from .ordinary_grant_caller import FirstOrdinaryGrant, FixedOrdinaryGrantCaller
from .ordinary_provisioning import OrdinaryProvisioner
from .ordinary_provisioning_caller import (
    FixedOrdinaryProvisioningCaller, FixedOrdinaryWorkspaceCaller,
    ReviewedOrdinaryProvisioning, ReviewedOrdinaryWorkspace, _PUBLISH_INTENT, _retain,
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
        with _dispatch_root(self._root) as root_fd:
            try:
                os.mkdir(segment, mode=0o700, dir_fd=root_fd)
            except FileExistsError:
                pass
            with _handoff_directory(self._root / segment) as directory_fd:
                _retain(directory_fd, 'ordinary-dispatch.original',
                        {'key': key, 'preimage_sha256': digest(preimage)})
            os.fsync(root_fd)
        return self._action(self._root / segment, lambda: reviewed)()


@contextmanager
def _dispatch_root(root):
    require(root == root.resolve(strict=True), 'ordinary_dispatch_root')

    def identity(info):
        # Siblings may create originals concurrently; link count can change.
        return info.st_dev, info.st_ino, info.st_uid, info.st_mode

    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = os.fstat(fd)
        require(stat.S_IMODE(before.st_mode) == 0o700 and before.st_uid == os.geteuid()
                and identity(before) == identity(root.lstat()), 'ordinary_dispatch_root')
        yield fd
        require(identity(before) == identity(root.lstat()), 'ordinary_dispatch_root_changed')
    finally:
        os.close(fd)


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


def mount_workspace_observer(*, root, workspace_roots, resolve_reviewed, classify_absence=False, metadata_only=False):
    """Read the exact native original or explicitly classify novel admission."""
    roots = dict(workspace_roots)
    require(isinstance(root, Path) and root.is_absolute() and '..' not in root.parts
            and callable(resolve_reviewed), 'ordinary_dispatch_mount')

    def observe(hint, *, expected_workspace_sha256=None):
        from .launcher import OrdinaryAdmissionCandidate
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project in roots,
                'ordinary_dispatch_intake_hint')
        reviewed = resolve_reviewed(hint)
        require(type(reviewed) is ReviewedOrdinaryWorkspace, 'ordinary_dispatch_intake_unresolved')
        require(expected_workspace_sha256 is None or
                reviewed.approved_workspace_sha256 == expected_workspace_sha256,
                'ordinary_dispatch_observation_plan_changed')
        plan = reviewed.plan
        require((plan.project, plan.attempt.scope.key.issue_id, plan.attempt.scope_sha256) ==
                    (hint.project, hint.issue_id, hint.scope_sha256)
                and digest(reviewed.preimage()) == reviewed.approved_workspace_sha256,
                'ordinary_dispatch_intake_scope_changed')
        key = _plan_key('workspace', plan)
        directory = root / digest(key)
        with _dispatch_root(root) as root_fd:
            try:
                os.stat(directory.name, dir_fd=root_fd, follow_symlinks=False)
            except FileNotFoundError:
                if not classify_absence:
                    return None
                # The existing writer creates the original directory before
                # any stage, so an absent directory and target are the only
                # novel disposition. Its no-replace locks still arbitrate a
                # race after this observation.
                with _dispatch_root(roots[hint.project]) as workspace_fd:
                    try:
                        os.stat(plan.issue_identifier, dir_fd=workspace_fd,
                                follow_symlinks=False)
                    except FileNotFoundError:
                        from .ordinary_admission_reconcile import WorkspaceAbsent
                        return WorkspaceAbsent(hint, reviewed.approved_workspace_sha256)
                require(False, 'ordinary_dispatch_workspace_target_occupied')
            try:
                with _handoff_directory(directory) as fd:
                    marker = _retained_handoff_bytes(fd, 'ordinary-dispatch.original', _LIMIT)
            except FileNotFoundError:
                # A created-but-incomplete original is not absence.
                return None
        require(marker == wire({'key':key, 'preimage_sha256':digest(reviewed.preimage())}),
                'ordinary_dispatch_retained_workspace_changed')
        observer = FixedOrdinaryWorkspaceCaller(original_directory=directory, workspace_roots=roots,
            resolve_verified_workspace=lambda: reviewed)
        return observer.observe_retained(metadata_only=True) if metadata_only else observer.observe_retained()

    return observe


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


def _ordinary_intake(workspace_roots, resolve_reviewed, reviewed_type, mount):
    """Restrict a role's standing receiver to its own exact authorized input."""
    from .launcher import OrdinaryAdmissionCandidate

    roots = dict(workspace_roots)
    require(bool(roots) and callable(resolve_reviewed), 'ordinary_dispatch_intake_mount')

    def receive(hint):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project in roots,
                'ordinary_dispatch_intake_hint')
        reviewed = resolve_reviewed(hint)
        require(type(reviewed) is reviewed_type, 'ordinary_dispatch_intake_unresolved')
        plan = reviewed.plan
        require(plan.project == hint.project and plan.attempt.scope.key.issue_id == hint.issue_id
                and plan.attempt.scope_sha256 == hint.scope_sha256,
                'ordinary_dispatch_intake_scope_changed')
        # The resolver selected once. Per-original journalling and authority
        # checks remain in the established owner action, not in this receiver.
        return mount(workspace_roots=roots, resolve_reviewed=lambda: reviewed)()

    return receive


def mount_workspace_intake(*, root, workspace_roots, resolve_reviewed):
    """Use only inside the installed native workspace custodian boundary."""
    receive = _ordinary_intake(workspace_roots, resolve_reviewed, ReviewedOrdinaryWorkspace,
                               lambda **kwargs: mount_workspace_owner(root=root, **kwargs))

    def prepare(hint):
        # Keep lookup and all writes on the same side of retirement. The
        # synchronous receiver owns the lock even if its caller goes away
        # while the Native placement thread is still running.
        with shared_retirement_fence():
            return receive(hint)

    return prepare


def mount_provisioning_intake(*, root, workspace_roots, workspace_uid, identity,
                              transport, control_identity, installation_sha256, resolve_reviewed):
    """Use only inside the installed Control boundary with an authenticated ingress."""
    return _ordinary_intake(workspace_roots, resolve_reviewed, ReviewedOrdinaryProvisioning,
        lambda **kwargs: mount_provisioning_owner(root=root, workspace_uid=workspace_uid,
            identity=identity, transport=transport, control_identity=control_identity,
            installation_sha256=installation_sha256, **kwargs))


def mount_completion_owner(*, root, transport, control_identity,
                           installation_sha256, resolve_reviewed):
    def key(inputs):
        require(type(inputs) is ReviewedOrdinaryCompletion, 'ordinary_dispatch_completion')
        body, _ = inputs.request()
        return RetainedOrdinaryCompletion(inputs.fence.scope, inputs.claim_request_id,
                                          inputs.attempt_id).key(), body

    return _OwnerDispatch(root, resolve_reviewed, lambda directory, resolve:
        FixedOrdinaryCompletionCaller(transport, control_identity=control_identity,
            installation_sha256=installation_sha256, original_directory=directory,
            resolve_reviewed_original=resolve), key)


def mount_completion_intake(*, root, transport, control_identity, installation_sha256,
                            projects, resolve_reviewed):
    """Bind an independent review to the exact native completion notification."""
    from .native_composition import OrdinaryCompletionSignal

    enabled = frozenset(token(project) for project in projects)
    require(bool(enabled) and callable(resolve_reviewed), 'ordinary_dispatch_completion_mount')

    def receive(signal):
        require(type(signal) is OrdinaryCompletionSignal and signal.project in enabled,
                'ordinary_dispatch_completion_signal')
        selected = resolve_reviewed(signal)
        require(type(selected) is tuple and len(selected) == 3,
                'ordinary_dispatch_completion_unresolved')
        project, scope_sha256, reviewed = selected
        require(project == signal.project and scope_sha256 == signal.scope_sha256
                and type(reviewed) is ReviewedOrdinaryCompletion and reviewed.fence == signal.fence
                and (reviewed.attempt_id, reviewed.claim_request_id, reviewed.grant_sha256,
                     reviewed.run) == (signal.attempt_id, signal.claim_request_id,
                                       signal.grant_sha256, signal.run)
                and reviewed.request()[1] == signal.completion_sha256,
                'ordinary_dispatch_completion_original_changed')
        return mount_completion_owner(root=root, transport=transport, control_identity=control_identity,
            installation_sha256=installation_sha256, resolve_reviewed=lambda: reviewed)()

    return receive


@dataclass(frozen=True)
class RetainedOrdinaryProvisioning:
    """Exact scope and attempt from the installed owner's original selector."""

    scope: Scope
    attempt_id: str

    effective_grant_sha256: str | None = None
    request_id: str | None = None

    def key(self):
        require(type(self.scope) is Scope, 'ordinary_dispatch_retained_provisioning_scope')
        return {'stage': 'provision', 'scope': asdict(self.scope), 'attempt': token(self.attempt_id)}


def mount_provisioning_observer(*, root, transport, control_identity,
                                installation_sha256, resolve_retained):
    """Read the exact prior grant after restart, without selection or publication."""
    require(isinstance(root, Path) and root.is_absolute() and '..' not in root.parts
            and callable(resolve_retained), 'ordinary_dispatch_mount')

    def observe():
        selector = resolve_retained()
        require(type(selector) is RetainedOrdinaryProvisioning,
                'ordinary_dispatch_retained_provisioning_selector')
        key = selector.key()
        directory = root / digest(key)
        try:
            with _dispatch_root(root), _handoff_directory(directory) as fd:
                marker = _retained_handoff_bytes(fd, 'ordinary-dispatch.original', _LIMIT)
                retained = _retained_handoff_bytes(fd, _PUBLISH_INTENT, _LIMIT)
        except FileNotFoundError:
            require(False, 'ordinary_dispatch_retained_provisioning_missing')
        original = decode(retained, limit=_LIMIT)
        try:
            require(type(original) is dict and original.keys() == {'plan', 'grant', 'workspace'}
                    and retained == wire(original)
                    and marker == wire({'key': key, 'preimage_sha256': digest(original)}),
                    'ordinary_dispatch_retained_provisioning_changed')
            body = original['grant']
            grant = body['grant']
            require(grant['scope'] == key['scope'] and grant['attempt_ids'] == [key['attempt']],
                    'ordinary_dispatch_retained_provisioning_changed')
            request_id = token(body['request_id'])
            grant_sha256 = digest(grant)
            require((selector.effective_grant_sha256 is None
                     or grant_sha256 == pinned_sha(selector.effective_grant_sha256))
                    and (selector.request_id is None or request_id == token(selector.request_id)),
                    'ordinary_dispatch_retained_provisioning_changed')
        except (TypeError, KeyError, ValueError):
            require(False, 'ordinary_dispatch_retained_provisioning_changed')
        return FixedOrdinaryGrantCaller(transport, control_identity=control_identity,
            installation_sha256=installation_sha256, original_directory=directory).observe_retained(
                request_id=request_id, expected_grant_sha256=grant_sha256)

    return observe


@dataclass(frozen=True)
class ClaimedOrdinaryGrant:
    """Current same-original claim+grant from the installed authenticated owner reader."""
    project: str
    scope_sha256: str
    installation_sha256: str
    fence: ClaimFence
    attempt_id: str
    grant: FirstOrdinaryGrant


def mount_claimed_provisioning_observer(*, root, transport, control_identity,
                                       installation_sha256, resolve_claimed):
    """Recover an already-claimed grant by readback, not fresh admission.

    resolve_claimed(hint) must read the exact current claim plus its bound
    grant and attempt from the enrolled source. Foreign, expired, uncertain
    or missing originals must not be returned as ClaimedOrdinaryGrant.
    """
    from .launcher import OrdinaryAdmissionCandidate

    require(callable(resolve_claimed), 'ordinary_dispatch_claimed_observer_mount')
    installation = pinned_sha(installation_sha256)

    def observe(hint):
        require(type(hint) is OrdinaryAdmissionCandidate, 'ordinary_dispatch_claimed_hint')
        current = resolve_claimed(hint)
        require(type(current) is ClaimedOrdinaryGrant and type(current.fence) is ClaimFence
                and type(current.grant) is FirstOrdinaryGrant,
                'ordinary_dispatch_claimed_original_unverified')
        fence, grant = current.fence, current.grant
        require((current.project, fence.scope.key.issue_id, pinned_sha(current.scope_sha256),
                 pinned_sha(current.installation_sha256))
                == (hint.project, hint.issue_id, pinned_sha(hint.scope_sha256), installation)
                and (fence.scope, fence.source, fence.owner_session, current.attempt_id)
                == (grant.scope, grant.source, grant.worker_session, grant.attempt_id)
                and (fence.authority_id, fence.deployment_sha256, fence.policy_sha256)
                == (control_identity.authority_id, control_identity.deployment_sha256,
                    control_identity.policy_sha256)
                and fence.owner_session != control_identity.session_id,
                'ordinary_dispatch_claimed_original_changed')
        retained = RetainedOrdinaryProvisioning(grant.scope, grant.attempt_id,
            digest(grant.body()['grant']), grant.request_id)
        return mount_provisioning_observer(root=root, transport=transport, control_identity=control_identity,
            installation_sha256=installation, resolve_retained=lambda: retained)()

    return observe


@dataclass(frozen=True)
class RetainedOrdinaryCompletion:
    """Protected owner event identifying an existing completion, not review or admission."""

    scope: Scope
    claim_request_id: str
    attempt_id: str

    def key(self):
        require(type(self.scope) is Scope, 'ordinary_dispatch_retained_completion_scope')
        return {'stage': 'completion', 'scope': asdict(self.scope),
                'original': token(self.claim_request_id), 'attempt': token(self.attempt_id)}


def mount_completion_observer(*, root, transport, control_identity,
                              installation_sha256, resolve_retained):
    """Observe the exact owner-selected original, never choose intake or send."""
    require(isinstance(root, Path) and root.is_absolute() and '..' not in root.parts
            and callable(resolve_retained), 'ordinary_dispatch_mount')

    def missing():
        require(False, 'ordinary_dispatch_retained_completion_missing')

    def observe():
        selector = resolve_retained()
        require(type(selector) is RetainedOrdinaryCompletion,
                'ordinary_dispatch_retained_completion_selector')
        key = selector.key()
        directory = root / digest(key)
        try:
            with _dispatch_root(root), _handoff_directory(directory) as fd:
                marker = _retained_handoff_bytes(fd, 'ordinary-dispatch.original', _LIMIT)
                retained = _retained_handoff_bytes(fd, _NAME, _LIMIT)
                body = decode(retained, limit=_LIMIT)['body']
                require(_fence(body['fence']).scope == selector.scope
                        and body['claim_request_id'] == selector.claim_request_id
                        and body['attempt_id'] == selector.attempt_id
                        and marker == wire({'key': key, 'preimage_sha256': digest(body)}),
                        'ordinary_dispatch_retained_completion_changed')
        except FileNotFoundError:
            missing()
        # The one-original caller's retained branch only observes. Even if
        # the journal is removed between these checks, missing() cannot send.
        try:
            return FixedOrdinaryCompletionCaller(transport, control_identity=control_identity,
                installation_sha256=installation_sha256, original_directory=directory,
                resolve_reviewed_original=missing)(expected_retained=retained)
        except FileNotFoundError:
            missing()

    return observe
