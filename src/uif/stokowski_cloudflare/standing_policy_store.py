"""Atomic approval-source custody. The publisher consumes reviewed bytes only."""

from dataclasses import asdict
import fcntl
import os
from pathlib import Path
import stat
import tempfile

from ..effect_authority import pinned_sha
from ..handoff_store import digest, require, wire
from .ordinary_control_inputs import ApprovedPolicyHead, _absolute, _plan
from .remote_authority import protected_record

SCHEMA = 'uif.standing-control-policy/1'
PLAN_SCHEMA = 'uif.ordinary-approved-plans/1'
LIMIT = 128_000


def decode_snapshot(record, installation, projects):
    """Read a single consistent immutable snapshot, including the expected plan pin."""
    require(type(record) is dict and record.keys() == {'schema','head','envelope'}
            and record['schema'] == SCHEMA and type(record['head']) is dict
            and record['head'].keys() == {'installation_sha256','generation','policy_sha256'},
            'standing_policy_shape')
    head = ApprovedPolicyHead(**record['head'])
    envelope = record['envelope']
    require(type(envelope) is dict and envelope.keys() == {'schema','installation_sha256','entries'}
            and envelope['schema'] == PLAN_SCHEMA and type(envelope['entries']) is list
            and envelope['installation_sha256'] == head.installation_sha256 == installation
            and digest(envelope) == head.policy_sha256, 'standing_policy_pin')
    keys = set()
    for row in envelope['entries']:
        entry = _plan(row)
        key = (entry.plan.project, entry.plan.attempt.scope.key.issue_id)
        require(key not in keys and key[0] in projects
                and entry.installation_sha256 == installation, 'standing_policy_scope')
        keys.add(key)
    return head, envelope


def bind_standing_policy_snapshot(*, snapshot_path, installation_sha256, projects):
    path = _absolute(str(snapshot_path))
    installation = pinned_sha(installation_sha256)
    require(not isinstance(projects, str), 'standing_policy_projects')
    allowed = frozenset(projects)
    require(allowed and all(type(p) is str and p for p in allowed), 'standing_policy_projects')

    def read():
        return decode_snapshot(protected_record(path), installation, allowed)

    return read


def next_snapshot(current, approved, *, expected_current_sha256, reviewed_sha256,
                  installation_sha256, projects):
    """Allow only contiguous generation CAS or exact replay. Not an approval action."""
    installation = pinned_sha(installation_sha256)
    require(digest(approved) == pinned_sha(reviewed_sha256), 'standing_policy_review_pin')
    incoming, _ = decode_snapshot(approved, installation, projects)
    if current is None:
        require(expected_current_sha256 is None and incoming.generation == 1
                and approved['envelope']['entries'] == [], 'standing_policy_bootstrap_empty')
    else:
        prior, _ = decode_snapshot(current, installation, projects)
        if current == approved:
            return current
        require(digest(current) == pinned_sha(expected_current_sha256)
                and incoming.generation == prior.generation + 1, 'standing_policy_generation_conflict')
    return approved


def empty_baseline(*, installation_sha256):
    installation = pinned_sha(installation_sha256)
    env = {'schema':PLAN_SCHEMA,'installation_sha256':installation,'entries':[]}
    return {'schema':SCHEMA,'head':asdict(ApprovedPolicyHead(installation, 1, digest(env))),
            'envelope':env}


def publish_standing_policy(*, snapshot_path, independently_reviewed_record,
                           reviewed_sha256, expected_current_sha256,
                           installation_sha256, projects):
    """Existing root custodian publishes exact independently reviewed content.

    Neither this writer nor the Control reader decides which issue to approve.
    The fixed caller resolves file paths, project scope and the independent pin
    under the enrolled custodian; these are not scheduler-controlled inputs.
    """
    path = _absolute(str(snapshot_path))
    require(os.getuid() == os.geteuid() == 0 and not isinstance(projects, str),
            'standing_policy_publisher')
    allowed = frozenset(projects)
    require(allowed and all(type(p) is str and p for p in allowed), 'standing_policy_projects')
    for parent in path.parents:
        s = parent.lstat()
        require(stat.S_ISDIR(s.st_mode) and s.st_uid == 0 and not s.st_mode & 0o022,
                'standing_policy_custody')
    custody = path.parent.lstat()
    require(stat.S_IMODE(custody.st_mode) == 0o750 and custody.st_gid != 0,
            'standing_policy_custody')
    lock_path = path.with_name(path.name + '.lock')
    fd = os.open(lock_path, os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'rb') as lock:
        st = os.fstat(lock.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and st.st_nlink == 1
                and stat.S_IMODE(st.st_mode) == 0o600, 'standing_policy_lock')
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            current = protected_record(path)
        except FileNotFoundError:
            current = None
        incoming = next_snapshot(current, independently_reviewed_record,
            expected_current_sha256=expected_current_sha256, reviewed_sha256=reviewed_sha256,
            installation_sha256=installation_sha256, projects=allowed)
        raw = wire(incoming)
        require(len(raw) <= LIMIT, 'standing_policy_size')
        if current != incoming:
            temp_fd, tmp = tempfile.mkstemp(prefix='.standing-policy-', dir=path.parent)
            try:
                with os.fdopen(temp_fd, 'wb') as out:
                    os.fchown(out.fileno(), 0, custody.st_gid)
                    os.fchmod(out.fileno(), 0o640)
                    out.write(raw)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(tmp, path)
            finally:
                Path(tmp).unlink(missing_ok=True)
        # Reconcile identical replay after an interrupted directory fsync.
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        postimage = protected_record(path)
        head, envelope = decode_snapshot(postimage, installation_sha256, allowed)
        require(incoming == postimage, 'standing_policy_postimage')
        return {'head':asdict(head),'snapshot_sha256':digest(incoming),'entries':len(envelope['entries'])}


def main(argv=None):
    """Fixed owner-side publish/readback entry point; no grant or network call."""
    import argparse
    from ..handoff_store import Hold

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('publish', 'observe'))
    parser.add_argument('--snapshot', required=True)
    parser.add_argument('--installation', required=True)
    parser.add_argument('--project', action='append', required=True)
    parser.add_argument('--reviewed-record')
    parser.add_argument('--reviewed-sha256')
    parser.add_argument('--expected-current-sha256')
    args = parser.parse_args(argv)
    try:
        if args.action == 'publish':
            record = protected_record(_absolute(args.reviewed_record))
            result = publish_standing_policy(snapshot_path=args.snapshot,
                independently_reviewed_record=record, reviewed_sha256=args.reviewed_sha256,
                expected_current_sha256=args.expected_current_sha256,
                installation_sha256=args.installation, projects=args.project)
        else:
            read = bind_standing_policy_snapshot(snapshot_path=args.snapshot,
                installation_sha256=args.installation, projects=args.project)
            head, env = read()
            result = {'head':asdict(head),'entries':len(env['entries'])}
    except (OSError, Hold) as exc:
        # Never print filenames, plan bytes or attacker-supplied parameters.
        reason = str(exc) if isinstance(exc, Hold) else 'standing_policy_custody_unavailable'
        parser.exit(1, f'Standing policy held: {reason}\n')
    print(wire(result).decode())


if __name__ == '__main__':
    main()
