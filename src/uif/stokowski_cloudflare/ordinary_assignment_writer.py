"""Privileged file-only publication of an approved, already-granted assignment."""
import os
from pathlib import Path
import stat

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import digest, require, wire
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_owner_transport import _ADMISSION, _uid, owner_ingress
from . import ordinary_provisioning as store
from .ordinary_provisioning_caller import ReviewedOrdinaryProvisioning


def bind_protected_assignment_writer(*, release_sha256, control_uid, workspace_uid, identity,
                                      installation_sha256, workspace_roots, resolve_reviewed,
                                      observe_grant):
    """Mount a narrow publisher; no grant, shell, arbitrary paths, or credentials.

    The enrolled writer independently resolves the approved plan and reads the
    existing authority grant original. The socket request is only a work hint.
    """
    release = pinned_sha(release_sha256)
    installation = pinned_sha(installation_sha256)
    require(_uid(control_uid) != 0 and _uid(workspace_uid) not in (0, control_uid)
            and type(identity) is AuthorityIdentity and callable(resolve_reviewed)
            and callable(observe_grant) and os.getuid() == os.geteuid() == 0,
            'ordinary_assignment_writer_binding')
    roots = {project:Path(path) for project,path in workspace_roots.items()}
    require(bool(roots) and len(set(roots.values())) == len(roots)
            and all(p.is_absolute() and p != Path('/') and '..' not in p.parts for p in roots.values()),
            'ordinary_assignment_writer_roots')

    def publish(hint):
        require(os.getuid() == os.geteuid() == 0 and type(hint) is OrdinaryAdmissionCandidate
                and hint.project in roots, 'ordinary_assignment_writer_hint')
        approved = resolve_reviewed(hint)
        require(type(approved) is ReviewedOrdinaryProvisioning, 'ordinary_assignment_writer_approval')
        _, observation = approved.verified()
        original = approved.grant
        plan = approved.plan
        require((plan.project, plan.attempt.scope.key.issue_id, plan.attempt.scope_sha256) ==
                (hint.project, hint.issue_id, hint.scope_sha256), 'ordinary_assignment_writer_scope')
        root = roots[hint.project]
        record = store.provisioning_record(plan, original, observation, identity=identity,
                                           installation=installation, root=root)
        require(observe_grant(original) == {'grant_sha256':record['grant_sha256']},
                'ordinary_assignment_writer_grant_unverified')
        require(resolve_reviewed(hint) == approved, 'ordinary_assignment_writer_approval_changed')
        path = root / plan.issue_identifier
        meta = path.lstat()
        require(path.resolve(strict=True) == path and stat.S_ISDIR(meta.st_mode)
                and stat.S_IMODE(meta.st_mode) == 0o700 and meta.st_uid == workspace_uid
                and (meta.st_dev, meta.st_ino) == (observation['device'], observation['inode']),
                'ordinary_assignment_writer_workspace')
        with store._protected_directory(store.PROVISIONING_ROOT, 0) as fd:
            created = store._publish_at(fd, hint.issue_id+'.json', wire(record), 0)
        return {'provisioning_sha256':digest(record),'created':created}

    return owner_ingress(kind=_ADMISSION, native_uid=control_uid,
                         release_sha256=release, receive=publish)


def bind_assignment_publication_hint(*, endpoint, control_uid, release_sha256, timeout=5):
    """Send only a release-bound hint; observe the file to prove publication."""
    from .ordinary_owner_transport import OwnerEndpoint, _notify

    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid == 0 and _uid(control_uid) != 0
            and type(timeout) is int and 1 <= timeout <= 60, 'ordinary_assignment_writer_binding')

    def notify(hint):
        require(os.getuid() == os.geteuid() == control_uid
                and type(hint) is OrdinaryAdmissionCandidate, 'ordinary_assignment_writer_role')
        _notify(endpoint, release, _ADMISSION, hint, timeout)

    return notify
