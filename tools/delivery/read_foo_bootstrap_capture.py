"""Preserve a measured legacy Native cohort for both isolated cold starts.

The caller authenticates the predecessor and supplies the pinned, independent
capture and current owner reads under exclusion. Only the renderer contacts
Native. The cold ports reopen the protected capture and actual settlement
files. They complement the installer's live Authority and journal checks.
"""
from dataclasses import asdict, dataclass
from hashlib import sha256
from typing import Callable

from uif.effect_authority import pinned_sha
from uif.handoff_store import decode, digest, require, wire
from uif.stokowski_foo_held_checkpoint import _CUSTODY
from uif.stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation
from uif.stokowski_foo_held_settlements import verify_settlements
from uif.stokowski_foo_isolated_hold import parse_inert_original
from uif.stokowski_foo_isolation_artifacts import _path, _read
from tools.delivery.read_foo_bootstrap_settlements import _directory, _opened, _read as _file


@dataclass(frozen=True)
class CapturePorts:
    read_surviving_original: Callable
    read_custody: Callable
    read_settlements: Callable


def _scope(intent, projects, reservations, workspace_root, native_uid, capture_sha256):
    require(type(intent) is HeldOverlayIntent and type(projects) is tuple and len(projects) == 6
            and 'UIF' in projects and tuple(sorted(set(projects))) == projects
            and type(reservations) is tuple and reservations
            and all(type(r) is HeldReservation for r in reservations)
            and tuple(r.fence_sha256 for r in reservations) ==
            tuple(sorted({r.fence_sha256 for r in reservations}))
            and digest(dict(projects=projects, reservations=[asdict(r) for r in reservations]))
            == intent.custody_sha256 and type(native_uid) is int and native_uid > 0,
            'foo_bootstrap_capture_scope')
    return dict(schema='uif.foo-bootstrap-capture/1', intent_sha256=digest(asdict(intent)),
                installation_sha256=intent.installation_sha256, operation_sha256=intent.operation_sha256,
                predecessor_invocation=intent.predecessor_invocation, native_uid=native_uid,
                workspace_root=str(_path(str(workspace_root))), capture_sha256=pinned_sha(capture_sha256))


def _cohort(scope, capture, reservations, direction):
    require(type(capture) is dict and set(capture) == {
        'authority','failed','journals_sha256','marks','settling'}
        and digest(capture) == scope['capture_sha256']
        and capture['authority'] == [[r.fence_sha256,r.claim_sha256] for r in reservations]
        and pinned_sha(capture['journals_sha256'])
        and type(capture['settling']) is list and type(capture['marks']) is dict,
        'foo_bootstrap_capture_inventory')
    by_fence = {r.fence_sha256:r for r in reservations}
    failed = capture['failed']
    require(type(failed) is dict and set(failed) == (_CUSTODY - {'journal_sha256','replay_fence_sha256'})
            | {'issue_id','issue_identifier','state_name','status','session_id'}
            and failed['issue_identifier'].startswith('UIF-') and failed['fence_sha256'] in by_fence,
            'foo_bootstrap_capture_failed')
    held = by_fence[failed['fence_sha256']]
    require(held.claim_sha256 == failed['claim_sha256'], 'foo_bootstrap_capture_claim')
    hold = parse_inert_original(wire(dict(schema='uif.isolated-failed-original/1',
        hold=dict(failed, direction=direction, journal_sha256=held.journals_sha256,
                  replay_fence_sha256=held.replay_fence_sha256,
                  attempt={'unavailable':'attempt'}, error={'unavailable':'error'}))), direction=direction)
    rows,links = [],[]
    for entry in capture['settling']:
        require(type(entry) is list and len(entry) == 8 and entry[-1] in by_fence
                and entry[-1] != held.fence_sha256 and entry[0] != failed['issue_id']
                and entry[1] != failed['issue_identifier'] and entry[1].startswith('UIF-'),
                'foo_bootstrap_capture_settling')
        uid,name,state,attempt,sid,settlement,workspace,fence = entry
        rows.append(dict(project='UIF', issue_id=uid, issue_identifier=name, state_name=state,
                         attempt=attempt, session_id=sid, status='settling',
                         settlement_sha256=settlement, workspace_sha256=workspace))
        links.append(dict(issue_id=uid, attempt_id=sid, **asdict(by_fence[fence])))
    verify_settlements(rows,links,reservations)
    require(set(capture['marks']) == {held.fence_sha256, *(link['fence_sha256'] for link in links)}
            and all(pinned_sha(v) for v in capture['marks'].values()), 'foo_bootstrap_capture_marks')
    return hold,rows,links


def _files(scope, rows):
    uid = scope['native_uid']
    root = _path(scope['workspace_root'])
    _directory(root,uid)
    for row in rows:
        workspace = root / row['issue_identifier']
        info = _directory(workspace,uid)
        require(digest(dict(path=str(workspace),device=info.st_dev,inode=info.st_ino))
                == row['workspace_sha256'], 'foo_bootstrap_capture_workspace')
        path = workspace / '.stokowski'
        _directory(path,uid)
        with _opened(path) as fd:
            raw,_ = _file(fd,'settlement.json',uid,512*1024)
        require(sha256(raw).hexdigest() == row['settlement_sha256']
                and _directory(workspace,uid) == info, 'foo_bootstrap_capture_settlement_file')
        marker = row.get('scoped_author_original')
        if marker is not None:
            from uif.stokowski_foo_held_settlements import scoped_settlement_original
            record = decode(raw,limit=512*1024)
            require(scoped_settlement_original(record) == marker
                    and record.get('issue_id') == row['issue_id']
                    and record.get('identifier') == row['issue_identifier']
                    and record.get('state') == row['state_name']
                    and 'attempt' in record and wire(record['attempt']) == wire(row['attempt']),
                    'foo_bootstrap_capture_scoped_author')


def render_bootstrap_capture(*, capture, read_running, read_reservations, read_direct_journal, verify_scope, **inputs):
    """Return canonical bytes only, after comparing the complete live cohort twice."""
    scope = _scope(**inputs)
    encoded = wire(dict(scope=scope,capture=capture))
    for _ in range(2):
        require(verify_scope() is True and read_reservations() == inputs['reservations'],
                'foo_bootstrap_capture_live_scope')
        hold,rows,_ = _cohort(scope,capture,inputs['reservations'],'forward')
        # Legacy capture names the raw tree inventory. Each HeldReservation
        # carries a different digest over enrolled owner rows for its fence.
        require(digest(read_direct_journal()) == capture['journals_sha256'],
                'foo_bootstrap_capture_direct_journal')
        expected = [asdict(hold.reservation),*rows]
        def projection(row):
            return (row['issue_id'],row['state_name'],row['status'],row.get('session_id'))
        running = read_running()
        require(type(running) is list and len(running) == len(expected)
                and sorted(map(projection,running)) == sorted(map(projection,expected)),
                'foo_bootstrap_capture_live')
        _files(scope,rows)
        require(verify_scope() is True and wire(dict(scope=scope,capture=capture)) == encoded,
                'foo_bootstrap_capture_changed')
    return encoded


def bind_bootstrap_capture(*, path, sha256, verify_installer_exclusion, **inputs):
    """Reopen only the independent record. Never query a retired Native dashboard."""
    scope = _scope(**inputs)
    path,pin = _path(str(path)),pinned_sha(sha256)

    def read(operation,invocation,direction,*,files=False):
        require(operation == scope['operation_sha256'] and invocation == scope['predecessor_invocation']
                and verify_installer_exclusion() is True, 'foo_bootstrap_capture_exclusion')
        raw = _read(path,pin)
        value = decode(raw,limit=1024*1024)
        require(type(value) is dict and set(value) == {'scope','capture'}
                and value['scope'] == scope and wire(value) == raw, 'foo_bootstrap_capture_binding')
        result = _cohort(scope,value['capture'],inputs['reservations'],direction)
        if files:
            _files(scope,result[1])
        require(verify_installer_exclusion() is True, 'foo_bootstrap_capture_exclusion')
        return result

    def original(operation,invocation,direction):
        return read(operation,invocation,direction)[0]

    def custody(issue_id):
        row = original(scope['operation_sha256'],scope['predecessor_invocation'],'forward').reservation
        require(row.issue_id == issue_id, 'foo_bootstrap_capture_issue')
        return {key:getattr(row,key) for key in _CUSTODY}

    def settlements(operation,invocation):
        return read(operation,invocation,'forward',files=True)[1:]

    return CapturePorts(original,custody,settlements)
