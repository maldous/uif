"""Privileged file-only publication of an approved, already-granted assignment."""
import os
from pathlib import Path
import stat
from dataclasses import asdict

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import digest, require, wire
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_owner_transport import _ADMISSION, _uid, owner_ingress
from . import ordinary_provisioning as store
from .ordinary_provisioning_caller import ReviewedOrdinaryProvisioning


_GRANT_RECEIPT = 'assignment-grant-receipt.json'
_GRANT_RECEIPT_SCHEMA = 'uif.ordinary-assignment-grant-receipt/1'


def _grant_key(original):
    """The Control journal key is a property of the immutable original."""
    return digest({'scope': asdict(original.scope), 'attempt': original.attempt_id})


def _read_control_grant_receipt(*, journal_root, control_uid, control_identity,
                                installation_sha256, original):
    """Read a Control-authored grant receipt without a Control credential.

    Root is allowed to read this one non-secret immutable handoff, but never
    write the Control journal or use its authority transport.  The directory
    and member ownership checks make the enrolled Control identity explicit.
    """
    from .ordinary_grant_caller import FirstOrdinaryGrant

    require(os.getuid() == os.geteuid() == 0 and isinstance(journal_root, Path)
            and journal_root.is_absolute() and journal_root != Path('/')
            and '..' not in journal_root.parts and _uid(control_uid) != 0
            and type(control_identity) is AuthorityIdentity
            and type(original) is FirstOrdinaryGrant, 'ordinary_assignment_writer_receipt_binding')
    installation = pinned_sha(installation_sha256)
    root = journal_root.lstat()
    require(stat.S_ISDIR(root.st_mode) and stat.S_IMODE(root.st_mode) == 0o700
            and root.st_uid == control_uid and journal_root.resolve(strict=True) == journal_root,
            'ordinary_assignment_writer_receipt_custody')
    directory = journal_root / _grant_key(original)
    meta = directory.lstat()
    require(stat.S_ISDIR(meta.st_mode) and stat.S_IMODE(meta.st_mode) == 0o700
            and meta.st_uid == control_uid and directory.resolve(strict=True) == directory,
            'ordinary_assignment_writer_receipt_custody')
    # ``_retained_handoff_bytes`` is deliberately Control-owned.  Its UID
    # check would reject root, so duplicate its bounded immutable read after
    # retaining the same no-follow/custody invariants here.
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        handle = os.open(_GRANT_RECEIPT, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=fd)
        with os.fdopen(handle, 'rb') as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == control_uid
                    and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1
                    and 0 < info.st_size <= store.PROVISIONING_LIMIT,
                    'ordinary_assignment_writer_receipt_custody')
            raw = stream.read(store.PROVISIONING_LIMIT + 1)
            require(len(raw) == info.st_size and os.stat(_GRANT_RECEIPT, dir_fd=fd,
                    follow_symlinks=False).st_ino == info.st_ino,
                    'ordinary_assignment_writer_receipt_changed')
    finally:
        os.close(fd)
    from ..handoff_store import decode
    receipt = decode(raw, limit=store.PROVISIONING_LIMIT)
    require(type(receipt) is dict and set(receipt) == {
        'schema', 'hint', 'reviewed', 'control', 'installation_sha256', 'grant_receipt'
    } and receipt['schema'] == _GRANT_RECEIPT_SCHEMA
            and receipt['control'] == asdict(control_identity)
            and receipt['installation_sha256'] == installation
            and receipt['grant_receipt'] == {'grant_sha256': digest(original.body()['grant'])},
            'ordinary_assignment_writer_receipt_changed')
    return receipt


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


def bind_split_assignment_publication(*, control_uid, journal_root, identity, control_identity,
                                      installation_sha256, workspace_roots, transport, notify_writer):
    """Control creates at most one exact grant and notifies the file-only writer.

    The notification returns nothing authoritative. Re-read the immutable
    destination on uncertainty, not the transport ACK and not a new grant.
    """
    from .native_composition import _retain_handoff_original
    from .ordinary_grant_caller import FixedOrdinaryGrantCaller
    from .ordinary_owner_dispatch import _dispatch_root
    from .remote_authority import is_authority_transport

    installation = pinned_sha(installation_sha256)
    require(_uid(control_uid) != 0 and os.getuid() == os.geteuid() == control_uid
            and isinstance(journal_root, Path) and journal_root.is_absolute()
            and journal_root != Path('/') and '..' not in journal_root.parts
            and type(identity) is AuthorityIdentity and type(control_identity) is AuthorityIdentity
            and is_authority_transport(transport) and callable(notify_writer)
            and (identity.authority_id, identity.deployment_sha256, identity.policy_sha256) ==
                (control_identity.authority_id, control_identity.deployment_sha256,
                 control_identity.policy_sha256)
            and identity.session_id != control_identity.session_id, 'ordinary_assignment_split_binding')
    roots = {project:Path(path) for project, path in workspace_roots.items()}
    require(bool(roots) and len(set(roots.values())) == len(roots)
            and all(p.is_absolute() and p != Path('/') and '..' not in p.parts for p in roots.values()),
            'ordinary_assignment_writer_roots')

    def publish(hint, reviewed):
        require(os.getuid() == os.geteuid() == control_uid
                and type(hint) is OrdinaryAdmissionCandidate and type(reviewed) is ReviewedOrdinaryProvisioning
                and hint.project in roots, 'ordinary_assignment_split_binding')
        _, observed = reviewed.verified()
        plan, original = reviewed.plan, reviewed.grant
        require((plan.project, plan.attempt.scope.key.issue_id, plan.attempt.scope_sha256) ==
                (hint.project, hint.issue_id, hint.scope_sha256), 'ordinary_assignment_writer_scope')
        wanted = store.provisioning_record(plan, original, observed, identity=identity,
                                           installation=installation, root=roots[hint.project])
        wanted_raw = wire(wanted)

        def observe_assignment():
            with store._protected_directory(store.PROVISIONING_ROOT, 0) as fd:
                actual = store._read_record_at(fd, hint.issue_id + '.json', 0)
            require(actual is None or actual == wanted_raw, 'ordinary_assignment_split_receipt_changed')
            return actual is not None

        if observe_assignment():
            return {'provisioning_sha256':digest(wanted),'observed':True}
        key = digest({'scope':asdict(original.scope),'attempt':original.attempt_id})
        directory = journal_root / key
        with _dispatch_root(journal_root) as fd:
            try:
                os.mkdir(key, mode=0o700, dir_fd=fd)
            except FileExistsError:
                pass
            os.fsync(fd)
        grant = FixedOrdinaryGrantCaller(transport, control_identity=control_identity,
            installation_sha256=installation, original_directory=directory)
        grant.verify_enrolled_project(plan.project, original.scope, original.source,
                                      plan.attempt.expected_coordinator_epoch)
        grant_receipt = grant(original)
        require(grant_receipt == {'grant_sha256':wanted['grant_sha256']},
                'ordinary_assignment_writer_grant_unverified')
        # This is the only credential-free evidence the root writer receives.
        # It is written before notification, so a lost notification can be
        # reconciled against this same immutable Control original.
        _, workspace = reviewed.verified()
        _retain_handoff_original(directory, _GRANT_RECEIPT,
            wire({'schema': _GRANT_RECEIPT_SCHEMA, 'hint': asdict(hint),
                  'reviewed': {'plan': asdict(plan), 'grant': original.body(),
                               'workspace': workspace, 'approved_sha256': reviewed.approved_sha256},
                  'control': asdict(control_identity), 'installation_sha256': installation,
                  'grant_receipt': grant_receipt}), store.PROVISIONING_LIMIT)
        intent = _retain_handoff_original(directory, 'assignment-publication.original',
            wire({'schema':'uif.ordinary-assignment-notice/1','hint':asdict(hint),
                  'assignment_sha256':digest(wanted),'grant_sha256':wanted['grant_sha256']}),
            store.PROVISIONING_LIMIT)
        if intent.created:
            from ..handoff_store import Hold
            try:
                notify_writer(hint)
            except (Hold, OSError):
                pass
        require(observe_assignment(), 'ordinary_assignment_split_outcome_unknown')
        return {'provisioning_sha256':digest(wanted),'observed':True}

    return publish
