"""Exact owner-side ordinary plan provisioning; never schedules or claims work."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
import os
import re
from secrets import token_hex
import stat

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import token
from .native_assignment_projection import project_clean_assignment
from .remote_authority import NativeAssignment

PROVISIONING_ROOT = Path('/var/lib/uif-stokowski/commissioned-normal/ordinary-assignments-v1')
PROVISIONING_SCHEMA = 'uif.stokowski-ordinary-provisioning/1'
PROVISIONING_LIMIT = 64 * 1024
_UUID = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')


def is_ordinary_no_write_stage(project, scope, source, stage):
    """Accept the existing path or the exact UIF Assess-only plan type.

    This predicate confers no authority. The approved plan, enrolled Control
    grant, prepared workspace, and Native execution checks are still required.
    Standing intake continues to construct investigate plans only.
    """
    return stage == 'investigate' or (
        stage == 'assess' and project == 'UIF'
        and scope.key.project_id == 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
        and scope.repository_id == '1447590493'
        and source.repository == 'maldous/uif'
        and source.branch == 'develop'
    )


@dataclass(frozen=True)
class OrdinaryPlan:
    """Owner-approved workflow and work identity, not untrusted Linear instructions."""
    project: str
    issue_identifier: str
    stage: str
    attempt: NativeAssignment
    read_paths: tuple[str, ...] = ()

    def __post_init__(self):
        token(self.project)
        require(type(self.attempt) is NativeAssignment
                and _UUID.fullmatch(self.attempt.scope.key.issue_id)
                and type(self.issue_identifier) is str
                and re.fullmatch(r'[A-Z][A-Z0-9]*-[0-9]+', self.issue_identifier)
                and len(self.attempt.attempts) == 1 and self.attempt.previous is None
                and self.attempt.first_intent_sha256 is None,
                'ordinary_provisioning_candidate')
        require(type(self.stage) is str
                and is_ordinary_no_write_stage(self.project, self.attempt.scope,
                                              self.attempt.source, self.stage)
                and type(self.read_paths) is tuple and self.read_paths == (),
                'ordinary_provisioning_plan')


def prepare_workspace(plan, root, bundle, bundle_sha256):
    """Native workspace custodian only, under its existing exclusive private root.

    An occupied or uncertain final path is never replaced. Reuse requires the
    custodian's retained final observation; do not call this helper a second
    time to recover an uncertain placement.
    """
    from .native_workspace_preparation import prepare_detached_workspace, place_prepared_workspace

    require(type(plan) is OrdinaryPlan, 'ordinary_provisioning_candidate')
    candidate = root / plan.issue_identifier
    require(not os.path.lexists(candidate), 'ordinary_provisioning_existing_workspace')
    stage, observation = prepare_detached_workspace(root, bundle, bundle_sha256, plan.attempt.source)
    return place_prepared_workspace(root, stage, plan.issue_identifier, plan.attempt.source, observation)


@contextmanager
def _protected_directory(path, uid):
    require(path.is_absolute() and '..' not in path.parts, 'ordinary_provisioning_directory')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
    fd = os.open('/', flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            require(info.st_uid == uid and info.st_mode & 0o022 == 0 and info.st_mode & 0o001,
                    'ordinary_provisioning_directory')
        require(stat.S_IMODE(os.fstat(fd).st_mode) == 0o755, 'ordinary_provisioning_directory')
        expected = os.fstat(fd)
        yield fd
        current = path.lstat()
        require((expected.st_dev, expected.st_ino) == (current.st_dev, current.st_ino),
                'ordinary_provisioning_directory_changed')
    finally:
        os.close(fd)


def _read_record_at(fd, name, uid):
    try:
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
    except FileNotFoundError:
        return None
    with os.fdopen(handle, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid == uid and before.st_nlink == 1
                and stat.S_IMODE(before.st_mode) == 0o444 and 0 < before.st_size <= PROVISIONING_LIMIT,
                'ordinary_provisioning_custody')
        raw = stream.read(PROVISIONING_LIMIT + 1)
        def same(st):
            return (st.st_dev, st.st_ino, st.st_ctime_ns, st.st_size)
        require(len(raw) == before.st_size and same(before) == same(os.fstat(stream.fileno()))
                == same(os.stat(name, dir_fd=fd, follow_symlinks=False)), 'ordinary_provisioning_changed')
        return raw


def _publish_at(fd, name, raw, uid):
    from .native_composition import _rename_private_noreplace

    require(len(raw) <= PROVISIONING_LIMIT, 'ordinary_provisioning_size')
    prior = _read_record_at(fd, name, uid)
    if prior is not None:
        require(prior == raw, 'ordinary_provisioning_original_changed')
        os.fsync(fd)
        return False
    temp = '.ordinary-assignment-' + token_hex(16)
    handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=fd)
    try:
        with os.fdopen(handle, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fchmod(stream.fileno(), 0o444)
            os.fsync(stream.fileno())
        try:
            _rename_private_noreplace(fd, temp, name, error='ordinary_provisioning_publish')
            created = True
        except FileExistsError:
            created = False
        require(_read_record_at(fd, name, uid) == raw, 'ordinary_provisioning_original_changed')
        os.fsync(fd)
        return created
    finally:
        try:
            os.unlink(temp, dir_fd=fd)
        except FileNotFoundError:
            pass


def provisioning_record(plan, original, observation, *, identity, installation, root):
    """Project an exact reviewed original to the existing assignment bytes."""
    from .ordinary_grant_caller import FirstOrdinaryGrant
    require(type(plan) is OrdinaryPlan and type(original) is FirstOrdinaryGrant
            and type(identity) is AuthorityIdentity
            and isinstance(root, Path) and root.is_absolute(),
            'ordinary_provisioning_original_required')
    native = plan.attempt
    require((original.scope, original.source, original.reconstruction_sha256,
             original.worker_session, original.attempt_id) ==
            (native.scope, native.source, native.reconstruction_sha256,
             identity.session_id, native.attempts[0]), 'ordinary_provisioning_original_changed')
    issue = native.scope.key.issue_id
    assignment = decode(project_clean_assignment(native, identity, review_of={},
        workspace_root=root, issue_identifier=plan.issue_identifier, observation=observation),
        limit=PROVISIONING_LIMIT)[issue]
    assignment.update(project=plan.project, workspace_root=str(root))
    return {'schema': PROVISIONING_SCHEMA, 'installation_sha256': pinned_sha(installation),
            'authority': asdict(identity), 'coordinator_epoch': native.expected_coordinator_epoch,
            'project': plan.project, 'scope': asdict(native.scope), 'assignment': assignment,
            'admissions': {plan.stage: {'project': plan.project, 'scope_sha256': native.scope_sha256,
                                       'attempt': native.attempts[0], 'write_roots': [],
                                       'read_paths': list(plan.read_paths)}},
            'grant_sha256': digest(original.body()['grant'])}


class OrdinaryProvisioner:
    """Protected publisher under the existing owner, not a peer or grant issuer.

    Mount with the existing FixedOrdinaryGrantCaller and just the approved Foo
    workspace roots. The invocation supplies a reviewed plan and the original
    workspace observation returned by the existing native workspace custodian.
    """
    def __init__(self, grant_caller, *, identity, installation_sha256, workspace_roots, workspace_uid):
        from .ordinary_grant_caller import FixedOrdinaryGrantCaller

        require(type(grant_caller) is FixedOrdinaryGrantCaller and type(identity) is AuthorityIdentity
                and type(workspace_uid) is int and workspace_uid > 0
                and type(workspace_roots) is dict and bool(workspace_roots)
                and len(set(workspace_roots.values())) == len(workspace_roots)
                and all(type(p) is str and Path(p).is_absolute() and '..' not in Path(p).parts
                        for p in workspace_roots.values()), 'ordinary_provisioning_owner_binding')
        self._grant_caller = grant_caller
        self._identity = identity
        self._installation = pinned_sha(installation_sha256)
        self._workspace_uid = workspace_uid
        # The installed owner supplies enabled projects, not a built-in roster.
        self._roots = {token(key): Path(value) for key, value in workspace_roots.items()}
        require(grant_caller._installation == self._installation
                and grant_caller._control.session_id != identity.session_id
                and all(getattr(grant_caller._control, key) == getattr(identity, key)
                        for key in ('authority_id', 'deployment_sha256', 'policy_sha256')),
                'ordinary_provisioning_owner_binding')

    def __call__(self, plan, original, observation):
        from .ordinary_grant_caller import FirstOrdinaryGrant

        require(type(plan) is OrdinaryPlan and type(original) is FirstOrdinaryGrant
                and plan.project in self._roots, 'ordinary_provisioning_original_required')
        native = plan.attempt
        root = self._roots[plan.project]
        issue = native.scope.key.issue_id
        record = provisioning_record(plan, original, observation, identity=self._identity,
                                     installation=self._installation, root=root)
        raw = wire(record)
        named = issue + '.json'
        with _protected_directory(PROVISIONING_ROOT, 0) as fd:
            prior = _read_record_at(fd, named, 0)
            if prior is not None:
                require(prior == raw, 'ordinary_provisioning_original_changed')
                return {'provisioning_sha256': digest(record), 'created': False}
            path = root / plan.issue_identifier
            info = path.lstat()
            require(path.resolve(strict=True) == path and stat.S_ISDIR(info.st_mode)
                    and stat.S_IMODE(info.st_mode) == 0o700 and info.st_uid == self._workspace_uid
                    and (info.st_dev, info.st_ino) == (observation['device'], observation['inode']),
                    'ordinary_provisioning_workspace_custody')
            self._grant_caller.verify_enrolled_project(plan.project, native.scope, native.source,
                                                       native.expected_coordinator_epoch)
            receipt = self._grant_caller(original)
            require(receipt == {'grant_sha256': record['grant_sha256']},
                    'ordinary_provisioning_grant_unverified')
            self._grant_caller.verify_enrolled_project(plan.project, native.scope, native.source,
                                                       native.expected_coordinator_epoch)
            post = path.lstat()
            require((info.st_dev, info.st_ino, info.st_uid, info.st_mode) ==
                    (post.st_dev, post.st_ino, post.st_uid, post.st_mode)
                    and path.resolve(strict=True) == path, 'ordinary_provisioning_workspace_changed')
            created = _publish_at(fd, named, raw, 0)
            return {'provisioning_sha256': digest(record), 'created': created}
