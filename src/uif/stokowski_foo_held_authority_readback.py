"""Read the enrolled Authority's held-claim inventory without altering it."""

from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import sqlite3

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .quota_handoff import token
from .shared_issue_coordinator import _fence
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_retirement_stores import _files

_SCHEMA = 'uif.foo-held-authority-readback/1'
_MAX_ROWS = 256


@dataclass(frozen=True)
class ClosedAuthorityClaim:
    project: str
    issue_id: str
    operation_id: str
    fence_sha256: str
    claim_sha256: str
    grant_sha256: str
    request_id: str
    receipt_sha256: str
    release_sha256: str
    advances: tuple
    destinations: tuple
    candidate_binding_sha256: str | None
    author_terminal_sha256: str | None = None


def _canonical(value):
    require(type(value) is str, 'foo_held_authority_wire')
    raw = value.encode()
    row = decode(raw, limit=262144)
    require(wire(row) == raw, 'foo_held_authority_wire')
    return row


def _history_pin(db, issue, attempt, lease, original):
    """Pin the Authority rows that can replay or settle this retained claim.

    The ledger deliberately retains earlier generations.  A current lease alone
    is therefore insufficient for a restart guard: an old completion or receipt
    could otherwise be changed while the current claim remains byte-identical.
    Every selected row is joined through this issue's recorded generations,
    fences, attempts, or original request ids.  The query contains no broad
    table snapshots, so unrelated projects cannot make this claim's custody
    digest volatile.
    """
    # Bound both row counts and cumulative material before building the pin.
    remaining = 32 * 1024 * 1024

    def select(sql, parameters):
        nonlocal remaining
        result = []
        for row in db.execute(sql, parameters):
            remaining -= sum(len(v) if isinstance(v, bytes) else len(str(v).encode()) for v in row)
            require(remaining >= 0 and len(result) < 4096, 'foo_held_authority_history_size')
            result.append(row)
        return result

    generation_rows = select(
        'SELECT generation,record FROM claim_generations WHERE issue=? ORDER BY generation',
        (issue,))
    require(generation_rows, 'foo_held_authority_history_generation')
    generations, fences, request_ids, attempt_ids = [], set(), set(), {attempt}
    for generation, raw in generation_rows:
        record = _canonical(raw)
        record_lease, grant = record.get('lease'), record.get('grant')
        require(type(generation) is int and generation > 0 and type(record_lease) is dict
                and type(grant) is dict and type(record.get('request_id')) is str
                and type(record_lease.get('fence')) is dict
                and type(grant.get('attempt_ids')) is list
                and all(type(value) is str and token(value) for value in grant['attempt_ids']),
                'foo_held_authority_history_generation')
        scope_key = _fence(record_lease['fence']).scope.key
        require(issue == scope_key.workspace_id + ':' + scope_key.issue_id
                and generation == record_lease['fence']['generation'], 'foo_held_authority_history_scope')
        fence = wire(record_lease['fence']).decode()
        fences.add(fence)
        request_ids.add(record['request_id'])
        attempt_ids.update(grant['attempt_ids'])
        generations.append((generation, record))
    require(wire(original['lease']['fence']).decode() in fences
            and wire(lease['fence']).decode() in fences,
            'foo_held_authority_history_generation')
    attempts = select('SELECT id,issue FROM attempts WHERE issue=? ORDER BY id', (issue,))
    require(all(type(row[0]) is str and token(row[0]) and row[1] == issue for row in attempts),
            'foo_held_authority_history_attempt')
    # The Authority can retain a legitimate later attempt beyond the static
    # grant list.  Retain and pin it instead of rejecting the live claim.
    attempt_ids.update(row[0] for row in attempts)
    normal_deliveries = select(
        'SELECT issue,control_session,request_id,body FROM normal_deliveries WHERE issue=? ORDER BY issue',
        (issue,))
    require(all(type(row[2]) is str and token(row[2]) for row in normal_deliveries),
            'foo_held_authority_history_delivery')
    request_ids.update(row[2] for row in normal_deliveries)
    require(len(request_ids | attempt_ids) + 4 * len(fences) <= 4096, 'foo_held_authority_history_size')
    identifiers = tuple(sorted(request_ids | attempt_ids))
    placeholders = ','.join('?' for _ in identifiers)
    fences = tuple(sorted(fences))
    fence_marks = ','.join('?' for _ in fences)
    # These exact keys are the Authority's durable replay and terminal history.
    # A missing table is a failed enrollment, never an empty history fallback.
    rows = {
        'attempts': attempts,
        'current_grant': select('SELECT issue,body FROM grants WHERE issue=?', (issue,)),
        'effects': select('SELECT id,issue,op,attempt,account,amount,state,receipt,settled_at FROM effects '
                          'WHERE issue=? ORDER BY id', (issue,)),
        'destinations': select('SELECT d.id,d.result FROM destination_results d JOIN effects e '
                               'ON e.id=d.id WHERE e.issue=? ORDER BY d.id', (issue,)),
        'dispatches': select("SELECT peer,id,body FROM morgan_dispatch WHERE "
                             "json_extract(body,'$.claim.scope.key.workspace_id') || ':' || "
                             "json_extract(body,'$.claim.scope.key.issue_id')=? ORDER BY peer,id", (issue,)),
        'facts': select("SELECT f.id,f.body,a.realm FROM facts f LEFT JOIN authorizations a "
                        "ON a.kind='fact' AND a.id=f.id WHERE "
                        "json_extract(f.body,'$.completion.fence') IN (" + fence_marks
                        + ") OR json_extract(f.body,'$.current.fence') IN (" + fence_marks
                        + ") OR json_extract(f.body,'$.operation.fence') IN (" + fence_marks
                        + ") OR json_extract(f.body,'$.fence') IN (" + fence_marks
                        + ") OR f.id IN (SELECT 'gemma-settlement:' || receipt FROM effects WHERE issue=? "
                        "UNION ALL SELECT 'openrouter-settlement:' || receipt FROM effects WHERE issue=?) "
                        "ORDER BY f.id", (*fences, *fences, *fences, *fences, issue, issue)),
        'source_attempts': select('SELECT attempt,fence,approval,revision,byte_count,history_bytes,sealed '
                                  'FROM source_attempts WHERE attempt IN (' + placeholders
                                  + ') ORDER BY attempt', identifiers),
        'source_recovery': select('SELECT attempt,session,anchor FROM source_recovery WHERE attempt IN ('
                                  + placeholders + ') ORDER BY attempt,session', identifiers),
        'source_changes': select('SELECT attempt,revision,path,post_sha,body FROM source_changes WHERE attempt IN ('
                                 + placeholders + ') ORDER BY attempt,revision', identifiers),
        'source_paths': select('SELECT attempt,path,writable,mode,base_sha,git_blob,body FROM source_paths '
                               'WHERE attempt IN (' + placeholders + ') ORDER BY attempt,path', identifiers),
        'normal_deliveries': normal_deliveries,
        # Renewals create their own request ids.  Their receipts retain the
        # exact lease fence, so include both common result shapes as well as
        # all direct original ids.
        'receipts': select('SELECT peer,id,fingerprint,result FROM receipts WHERE id IN (' + placeholders
                               + ') OR json_extract(result,\'$.lease.fence\') IN (' + fence_marks
                               + ') OR json_extract(result,\'$.fence\') IN (' + fence_marks
                               + ") OR json_extract(result,'$.revoked') IN (" + fence_marks
                               + ") OR json_extract(result,'$.completion.fence') IN (" + fence_marks
                               + ') ORDER BY peer,id', (*identifiers, *fences, *fences, *fences, *fences)),
        'normal_delivery_receipts': select(
            'SELECT peer,id,issue,fingerprint FROM normal_delivery_receipts WHERE issue=? '
            'OR id IN (' + placeholders + ') ORDER BY peer,id', (issue, *identifiers)),
        'completions': select('SELECT fence,completion FROM completions WHERE fence IN (' + fence_marks
                                  + ') ORDER BY fence', fences),
        'historical_completions': select(
            'SELECT fence,record FROM historical_completions WHERE fence IN (' + fence_marks
            + ') ORDER BY fence', fences),
        'recovery_entries': select('SELECT fence,attempt,original,permit_sha FROM recovery_entries '
                                       'WHERE fence IN (' + fence_marks + ') ORDER BY fence', fences),
        'next_attempts': select('SELECT fence,previous,successor FROM next_attempts WHERE fence IN ('
                                    + fence_marks + ') ORDER BY fence,previous,successor', fences),
        'assessment_attestations': select(
            'SELECT fence,previous,successor,issuer,body FROM assessment_attestations WHERE fence IN ('
            + fence_marks + ') ORDER BY fence,previous,successor,issuer', fences),
        'assessment_dispatch': select('SELECT attempt,issue,intent_sha,fence,permit_sha,provider_op,'
                                          'report_binding_sha FROM assessment_dispatch WHERE issue=? '
                                          'OR attempt IN (' + placeholders + ') ORDER BY attempt',
                                          (issue, *identifiers)),
        'review_bindings': select('SELECT attempt,body FROM review_bindings WHERE attempt IN ('
                                      + placeholders + ') ORDER BY attempt', identifiers),
        'provider_results': select('SELECT id,response,gateway,issue,policy,body_sha,ack FROM provider_results '
                                       'WHERE issue=? OR id IN (' + placeholders + ') ORDER BY id',
                                       (issue, *identifiers)),
    }
    require(all(type(row) is tuple for table in rows.values() for row in table),
            'foo_held_authority_history_rows')
    # provider_results.response is intentionally a BLOB.  Preserve its exact
    # byte identity without handing binary data to the JSON custody format.
    def stable(value):
        if isinstance(value, bytes):
            return {'sha256': sha256(value).hexdigest(), 'size': len(value)}
        if isinstance(value, tuple):
            return tuple(stable(item) for item in value)
        require(value is None or type(value) in (str, int), 'foo_held_authority_history_value')
        return value
    return digest({'generations': generations,
                   **{name: tuple(stable(row) for row in table) for name, table in rows.items()}})


def _normal_attempts(db, issue, lease, grant, attempt):
    """Check the Control extension and each Native advance on this same fence."""
    f = lease['fence']
    attempts = grant['attempt_ids']
    require(len(attempts) == 1, 'foo_successor_claims_grant')
    author, = attempts
    selected = db.execute('SELECT body FROM grants WHERE issue=?', (issue,)).fetchall()
    require(len(selected) == 1, 'foo_successor_claims_grant')
    active = _canonical(selected[0][0])
    if active == grant:
        require(attempt == author, 'foo_successor_claims_grant')
        return (author,)
    saved = db.execute('SELECT control_session,request_id,body FROM normal_deliveries WHERE issue=?',
                       (issue,)).fetchall()
    require(len(saved) == 1, 'foo_successor_claims_grant')
    session, request, raw = saved[0]
    body = _canonical(raw)
    stages = active['attempt_ids']
    require(f['generation'] == 1 and len(stages) == len(set(stages)) == 3 and attempt in stages
            and stages[0] == author == body['expected_attempt_id']
            and body['grant'] == active and body['previous_sha256'] == digest(grant)
            and body['current']['fence'] == f and body['request_id'] == request
            and body['stage_attempts'] == [list(pair) for pair in zip(
                ('investigate','independent-review','publish'), stages, strict=True)]
            and active['review_of'] == {stages[1]:author}
            and active['scope'] == grant['scope'] and active['source'] == grant['source']
            and active['sessions'] == grant['sessions'] == [f['owner_session']]
            and session != f['owner_session'], 'foo_successor_claims_grant')
    installation, = db.execute('SELECT realm FROM installation WHERE singleton=1').fetchone()

    def receipt(peer, path, data):
        rows = db.execute('SELECT fingerprint,result FROM receipts WHERE peer=? AND id=?',
                          (installation + ':' + peer, data['request_id'])).fetchall()
        require(len(rows) == 1 and rows[0][0] == digest(dict(path=path, body=data)),
                'foo_successor_claims_receipt')
        return _canonical(rows[0][1])

    require(receipt(session, '/v1/ordinary/delivery/continue', body) == dict(grant_sha256=digest(active)),
            'foo_successor_claims_extension')
    used = stages[:stages.index(attempt)+1]
    for previous, successor in zip(used, used[1:]):
        require(db.execute('SELECT issue FROM attempts WHERE id=?', (successor,)).fetchall() == [(issue,)]
                and db.execute('SELECT 1 FROM next_attempts WHERE fence=? AND previous=? AND successor=?',
                    (wire(f).decode(), previous, successor)).fetchall() == [(1,)], 'foo_successor_claims_edge')
        request_id = digest(dict(lease=f['lease_id'], attempt=successor))
        replies = db.execute('SELECT result FROM receipts WHERE peer=? AND id=?',
                             (installation+':'+f['owner_session'], request_id)).fetchall()
        require(len(replies) == 1, 'foo_successor_claims_advance')
        current = _canonical(replies[0][0])['lease']
        advance = dict(current=current, expected_attempt_id=previous, attempt_id=successor, request_id=request_id)
        require(current['fence'] == f and receipt(f['owner_session'], '/v1/claim/attempt', advance)
                == dict(project='UIF', attempt_id=successor, lease=current), 'foo_successor_claims_advance')
    return tuple(used)


def _claim_pins(db, installation, epoch):
    require(db.execute('SELECT singleton,realm FROM installation').fetchall() ==
            [(1, installation)] and db.execute('SELECT singleton,epoch,stopped FROM control').fetchall()
            == [(1, epoch, 0)], 'foo_held_authority_realm')
    require(db.execute("SELECT 1 FROM effects WHERE state IS NULL OR state NOT IN ('verified','denied') LIMIT 1")
            .fetchone() is None, 'foo_held_authority_unresolved_effect')
    claims = db.execute("SELECT issue,attempt,lease,state FROM claims WHERE state!='released' "
                        "ORDER BY issue LIMIT ?", (_MAX_ROWS + 1,)).fetchall()
    require(len(claims) <= _MAX_ROWS, 'foo_held_authority_incomplete_inventory')
    pins = {}
    for issue, attempt, raw, state in claims:
        token(attempt)
        require(state in ('active', 'revoked', 'revoked-unstarted'), 'foo_held_authority_claim_state')
        lease = _canonical(raw)
        require(set(lease) == {'fence', 'expires_at'} and type(lease['fence']) is dict
                and type(lease['expires_at']) is int and lease['expires_at'] > 0,
                'foo_held_authority_lease')
        fence = _fence(lease['fence'])
        key = fence.scope.key
        require(issue == key.workspace_id + ':' + key.issue_id and fence.coordinator_epoch <= epoch,
                'foo_held_authority_claim_scope')
        stored = db.execute('SELECT record FROM claim_generations WHERE issue=? AND generation=?',
                            (issue, fence.generation)).fetchone()
        require(stored is not None, 'foo_held_authority_generation')
        original = _canonical(stored[0])
        require(type(original.get('lease')) is dict and type(original.get('grant')) is dict
                and wire(original['lease'].get('fence')) == wire(lease['fence'])
                and isinstance(original['grant'].get('attempt_ids'), list)
                and isinstance(original['grant'].get('sessions'), list)
                and (attempt in original['grant']['attempt_ids'] or
                     attempt in _normal_attempts(db, issue, lease, original['grant'], attempt))
                and fence.owner_session in original['grant']['sessions']
                and wire(original['grant'].get('scope')) == wire(lease['fence']['scope'])
                and wire(original['grant'].get('source')) == wire(lease['fence']['source']),
                'foo_held_authority_generation')
        pinned_sha(original.get('request_id'))
        key_pin = digest(lease['fence'])
        require(key_pin not in pins, 'foo_held_authority_duplicate_fence')
        pins[key_pin] = digest(dict(issue=issue, attempt=attempt, state=state,
                                    lease=lease, generation=original,
                                    replay_history=_history_pin(db, issue, attempt, lease, original)))
    return tuple(sorted(pins.items()))


def bind_foo_held_authority_readback(**options):
    """Return the enrolled, read-only Authority inventory under installer exclusion."""
    return _bind_snapshot(project_rows=None, **options)


def _bind_snapshot(*, project_rows, enrollment_path, enrollment_sha256,
                                     observe_authority, verify_installer_exclusion,
                                     installation_sha256=None):
    """Read the full active Authority inventory under installer exclusion.

    It accepts only a protected selection and repeated live owner identity.
    This component does not prove worker or filesystem quiescence; the
    accounting and journal owners must supply those independent readbacks.
    """
    require(isinstance(enrollment_path, Path) and enrollment_path.is_absolute()
            and callable(observe_authority) and callable(verify_installer_exclusion),
            'foo_held_authority_binding')
    pin = pinned_sha(enrollment_sha256)
    def enrollment():
        row = protected_record(enrollment_path)
        require(type(row) is dict and set(row) == {'schema', 'authority_unit', 'database',
                'installation_sha256', 'epoch'} and row['schema'] == _SCHEMA and digest(row) == pin
                and type(row['authority_unit']) is str and row['authority_unit'].endswith('.service')
                and type(row['epoch']) is int and row['epoch'] > 0,
                'foo_held_authority_enrollment')
        pinned_sha(row['installation_sha256'])
        return row
    expected = enrollment()
    if installation_sha256 is not None:
        require(expected['installation_sha256'] == pinned_sha(installation_sha256),
                'foo_held_authority_installation')
    path = Path(expected['database'])
    def observe():
        require(verify_installer_exclusion() is True and wire(enrollment()) == wire(expected),
                'foo_held_authority_exclusion')
        owner = observe_authority(expected['authority_unit'])
        require(type(owner) is ControlProcessIdentity, 'foo_held_authority_owner')
        try:
            before = _files(path)   # Validate the real DB and any existing WAL pair.
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=.25,
                                         isolation_level=None)) as db:
                db.enable_load_extension(False)
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16 * 1024 * 1024)
                db.execute('PRAGMA trusted_schema=OFF')
                db.execute('PRAGMA query_only=ON')
                remaining = 10000
                def operation_budget():
                    nonlocal remaining
                    remaining -= 1
                    return remaining <= 0
                db.set_progress_handler(operation_budget, 1000)
                db.execute('BEGIN')
                result = _claim_pins(db, expected['installation_sha256'], expected['epoch'])
                if project_rows is not None:
                    result = project_rows(db, result)
                require(_files(path) == before and observe_authority(expected['authority_unit']) == owner
                        and verify_installer_exclusion() is True and wire(enrollment()) == wire(expected),
                        'foo_held_authority_changed')
            return result
        except Hold:
            raise
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError) as exc:
            raise Hold('foo_held_authority_readback_unavailable') from exc
    return observe


def bind_foo_successor_claims(*, original_claims, project_id, repository_id,
                              **options):
    """Project additions from the very transaction that pinned the entire cohort."""
    from .stokowski_foo_successor_declarations import ExactAuthorityClaim
    require(type(original_claims) is tuple and original_claims
            and all(type(row) is tuple and len(row) == 2 for row in original_claims),
            'foo_successor_claims_original')
    frozen = {pinned_sha(fence): pinned_sha(claim) for fence, claim in original_claims}
    require(len(frozen) == len(original_claims), 'foo_successor_claims_original')
    for value in (project_id, repository_id):
        token(value)

    def project(db, rows):
        pins = dict(rows)
        require(frozen.items() <= pins.items(), 'foo_successor_claims_predecessor_changed')
        retained = db.execute("SELECT lease FROM claims WHERE state!='released'").fetchall()
        scopes = [_fence(doc['fence']).scope for (raw,) in retained
                  if digest((doc := _canonical(raw))['fence']) in frozen]
        workspaces = {s.key.workspace_id for s in scopes
                      if (s.key.project_id, s.repository_id) == (project_id, repository_id)}
        require(len(workspaces) == 1, 'foo_successor_claims_realm')
        workspace_id, = workspaces
        results = []
        for issue, attempt, raw, state in db.execute(
                "SELECT issue,attempt,lease,state FROM claims WHERE state!='released' ORDER BY issue"):
            lease = _canonical(raw)
            fence_pin = digest(lease['fence'])
            if fence_pin in frozen:
                continue
            fence = _fence(lease['fence'])
            key = fence.scope.key
            require(state == 'active' and key.project_id == project_id and key.workspace_id == workspace_id
                    and fence.scope.repository_id == repository_id and issue == workspace_id + ':' + key.issue_id,
                    'foo_successor_claims_scope')
            row = db.execute('SELECT record FROM claim_generations WHERE issue=? AND generation=?',
                             (issue, fence.generation)).fetchone()
            grant = _canonical(row[0])['grant']
            stages = _normal_attempts(db, issue, lease, grant, attempt)
            results.append(ExactAuthorityClaim('UIF', key.issue_id, stages[0], fence_pin,
                                               pins[fence_pin], digest(grant)))
        require(len(results) == len(pins) - len(frozen), 'foo_successor_claims_changed')
        return tuple(sorted(results, key=lambda item: item.fence_sha256))

    return _bind_snapshot(project_rows=project, **options)


def bind_foo_released_successor_claims(*, original_claims, project_id, repository_id,
                                       read_issue_ids, **options):
    """Join only newly admitted issues to the durable original release receipt."""
    from dataclasses import asdict
    from uuid import UUID
    from .effect_authority import (
        AuthorityIdentity, Completion, ReleaseRequest, ReleaseReceipt, transition_request_sha256,
    )

    require(callable(read_issue_ids), 'foo_released_successor_binding')
    frozen = {pinned_sha(a): pinned_sha(b) for a, b in original_claims}
    require(frozen and len(frozen) == len(original_claims), 'foo_released_successor_original')
    token(project_id)
    token(repository_id)

    def project(db, active_rows):
        require(frozen.items() <= dict(active_rows).items(), 'foo_released_successor_predecessor_changed')
        installation, = db.execute('SELECT realm FROM installation WHERE singleton=1').fetchone()
        retained = db.execute("SELECT lease FROM claims WHERE state!='released'")
        scopes = [_fence(row['fence']).scope for (raw,) in retained
                  if digest((row := _canonical(raw))['fence']) in frozen]
        spaces = {s.key.workspace_id for s in scopes
                  if (s.key.project_id, s.repository_id) == (project_id, repository_id)}
        require(len(spaces) == 1, 'foo_released_successor_realm')
        workspace, = spaces
        issue_ids = read_issue_ids()
        require(type(issue_ids) is tuple and len(issue_ids) <= _MAX_ROWS
                and all(type(x) is str and str(UUID(x)) == x for x in issue_ids)
                and tuple(sorted(set(issue_ids))) == issue_ids, 'foo_released_successor_issue_ids')
        out = []
        for uid in issue_ids:
            issue = workspace + ':' + uid
            closed = db.execute("SELECT attempt,lease FROM claims WHERE issue=? AND state='released'",
                                (issue,)).fetchall()
            if not closed:
                continue
            require(len(closed) == 1, 'foo_released_successor_duplicate')
            attempt, raw = closed[0]
            lease = _canonical(raw)
            fence = _fence(lease['fence'])
            key = fence.scope.key
            pin = digest(lease['fence'])
            require(set(lease) == {'fence', 'expires_at'} and type(lease['expires_at']) is int
                    and lease['expires_at'] > 0 and pin not in dict(active_rows)
                    and (key.issue_id, key.project_id, key.workspace_id, fence.scope.repository_id)
                    == (uid, project_id, workspace, repository_id), 'foo_released_successor_scope')
            generations = db.execute('SELECT record FROM claim_generations WHERE issue=? AND generation=?',
                                     (issue, fence.generation)).fetchall()
            require(len(generations) == 1, 'foo_released_successor_generation')
            original = _canonical(generations[0][0])
            grant = original['grant']
            token(attempt)
            require(original['lease']['fence'] == lease['fence'] and len(grant['attempt_ids']) == 1
                    and type(grant['sessions']) is list and fence.owner_session in grant['sessions']
                    and grant['scope'] == lease['fence']['scope'] and grant['source'] == lease['fence']['source'],
                    'foo_released_successor_generation')
            author, = grant['attempt_ids']
            advances = []
            binding = terminal = None
            if attempt != author:
                stages = _normal_attempts(db, issue, lease, grant, attempt)
                require(len(stages) == 3, 'foo_released_successor_stage')
                delivery = _canonical(db.execute('SELECT body FROM normal_deliveries WHERE issue=?',
                                                 (issue,)).fetchone()[0])
                candidate = delivery['candidate']
                require(digest(candidate) == delivery['candidate_sha256']
                        and candidate['binding']['issue_id'] == uid
                        and candidate['author_attempt_id'] == author, 'foo_released_successor_candidate')
                binding = digest(candidate['binding'])
                terminal = pinned_sha(candidate['author_terminal_sha256'])
                require(terminal == delivery['author_terminal_sha256'], 'foo_released_successor_terminal')
                for old, new in zip(stages, stages[1:]):
                    identifier = digest(dict(lease=fence.lease_id, attempt=new))
                    result = db.execute('SELECT result FROM receipts WHERE peer=? AND id=?',
                        (installation + ':' + fence.owner_session, identifier)).fetchone()
                    body = dict(current=_canonical(result[0])['lease'], expected_attempt_id=old,
                                attempt_id=new, request_id=identifier)
                    advances.append((identifier, digest(body)))
            destinations = []
            for op_id, raw_op, settled, result in db.execute(
                    "SELECT e.id,e.op,e.receipt,d.result FROM effects e JOIN destination_results d ON e.id=d.id "
                    "WHERE e.issue=? AND e.state='verified' ORDER BY e.id", (issue,)):
                operation = _canonical(raw_op)
                if operation['fence'] != lease['fence']:
                    continue
                require(operation['original_id'] == op_id and _canonical(result)['receipt_sha256'] == pinned_sha(settled),
                        'foo_released_successor_destination')
                destinations.append((pinned_sha(op_id), digest(operation)))
            completion_rows = db.execute('SELECT completion FROM completions WHERE fence=?',
                                         (wire(lease['fence']).decode(),)).fetchall()
            require(len(completion_rows) == 1, 'foo_released_successor_completion')
            done = _canonical(completion_rows[0][0])
            completion = Completion(fence, True, pinned_sha(done['receipt_sha256']))
            require(wire(done) == wire(asdict(completion)), 'foo_released_successor_completion')
            identity = AuthorityIdentity(fence.authority_id, fence.deployment_sha256,
                                         fence.policy_sha256, fence.owner_session)
            request = ReleaseRequest(identity, completion, digest({'release': done}))
            receipt = ReleaseReceipt(request.kind, request.request_id,
                                     transition_request_sha256(request), completion)
            fingerprint = digest(dict(path='/v1/release',
                                      body=dict(request_id=request.request_id, completion=done)))
            proofs = db.execute('SELECT fingerprint,result FROM receipts WHERE peer=? AND id=?',
                                (installation + ':' + fence.owner_session, request.request_id)).fetchall()
            require(proofs == [(fingerprint, wire(asdict(receipt)).decode())],
                    'foo_released_successor_receipt')
            claim = digest(dict(issue=issue, attempt=attempt, state='released', lease=lease,
                                generation=original, replay_history=_history_pin(db, issue, attempt, lease, original)))
            out.append(ClosedAuthorityClaim('UIF', uid, author, pin, claim, digest(grant),
                       pinned_sha(original['request_id']), completion.receipt_sha256, digest(asdict(receipt)),
                       tuple(advances), tuple(destinations), binding, terminal))
        require(read_issue_ids() == issue_ids, 'foo_released_successor_changed')
        return tuple(out)

    return _bind_snapshot(project_rows=project, **options)
