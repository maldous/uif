"""Native view of an authenticated same-issue Control delivery continuation.

The map retains references to already admitted originals, never another intake
or grant store. A cold owner must rehydrate the same receipt from Control.
"""
from dataclasses import asdict, replace
import os
import re
import subprocess

from .handoff_store import digest, require


def verify(composition, proof, admission):
    from .stokowski_control_normal_delivery import (
        NormalDeliveryContinuation, verify_normal_delivery_continuation)
    require(type(proof) is NormalDeliveryContinuation, 'normal_delivery_proof_type')
    assignment = proof.assignment
    remote = composition.remote
    verify_normal_delivery_continuation(proof, admission=admission, remote=remote,
        control_identity=proof.control_identity, installation_sha256=proof.installation_sha256,
        allow_stage_progression=True)
    require(proof.candidate_sha256 == digest(asdict(proof.candidate)),
            'normal_delivery_candidate_changed')
    status = remote.status()
    require(status.get('role') == 'native' and status.get('stopped') is False
            and status.get('installation_sha256') == status.get('commissioned_sha256')
            == proof.installation_sha256
            and status.get('coordinator_epoch') == assignment.expected_coordinator_epoch,
            'normal_delivery_installation_changed')
    current = remote.read_claim(proof.claim.project, assignment.scope.key.issue_id, False)
    require(current is not None and current.lease.fence == proof.claim.lease.fence
            and current.attempt_id in assignment.attempts
            and remote.verify_claim(remote.identity, current) is True
            and current.lease.expires_at > remote.clock().timestamp(),
            'normal_delivery_current_claim_changed')
    if assignment.previous is not None:
        require(current.lease.fence.generation == assignment.previous.fence.generation + 1
                and current.lease.fence.lease_id != assignment.previous.fence.lease_id,
                'normal_delivery_reclaimed_claim_changed')
    else:
        require(current.lease.fence.generation == 1, 'normal_delivery_first_claim_changed')
    info = proof.workspace.lstat()
    require(proof.workspace.resolve(strict=True) == proof.workspace
            and (info.st_dev, info.st_ino) == proof.workspace_directory,
            'normal_delivery_workspace_changed')
    return current


def install(composition, owner, issue, attempt, proof):
    from .stokowski_writable_native_admission import WritableNativeAuthorAdmission
    from .stokowski_control_normal_delivery import NormalDeliveryContinuation
    require(type(proof) is NormalDeliveryContinuation, 'normal_delivery_proof_type')
    assignment, key = proof.assignment, issue.id
    base = (composition._provisioned_record(key, assignment.expected_coordinator_epoch,
                                          assignment.scope.key.workspace_id)
            if assignment.previous is None else None)
    author_assignment = replace(assignment, attempts=(assignment.attempts[0],),
        expected_grant_sha256=(proof.predecessor_grant_sha256 if assignment.previous is None else None))
    if assignment.previous is not None or base is None:
        # The locator supplies no rights. The enrolled runtime reopens the real
        # retained Root decision and placement and returns both authenticated
        # values. Do not make a reclaimed issue look like a first provisioned row.
        remote = composition.remote
        claim = remote.read_claim(proof.claim.project, key, False)
        require(claim is not None and claim.lease.fence == proof.claim.lease.fence
                and remote.verify_claim(remote.identity, claim) is True,
                'normal_delivery_current_claim_changed')
        observe = getattr(composition, '_normal_delivery_retained_workspace', None)
        require(callable(observe), 'normal_delivery_original_admission_unavailable')
        observed = observe(owner.project_name, key, assignment.scope_sha256, author_assignment)
        require(type(observed) is tuple and len(observed) == 2,
                'normal_delivery_original_admission_unavailable')
        admission, receipt = observed
        require(type(admission) is WritableNativeAuthorAdmission
                and admission.assignment == author_assignment
                and (admission.project, admission.issue_identifier, admission.workspace,
                     admission.workspace_directory, admission.approved_paths)
                == (owner.project_name, issue.identifier, proof.workspace,
                    proof.workspace_directory, proof.approved_paths),
                'normal_delivery_original_changed')
        from .stokowski_writable_native_admission import _placement
        _placement(admission, owner.cfg.workspace.resolved_root().resolve(strict=True),
                   os.geteuid(), receipt)
        placement = receipt['workspace']
        # Read-only configuration projection for the existing continuation map;
        # never published as a provisioned record or used to acquire a claim.
        data = {'project': admission.project, 'attempts': list(author_assignment.attempts),
            'source': asdict(author_assignment.source),
            'reconstruction_sha256': author_assignment.reconstruction_sha256,
            'scope_sha256': author_assignment.scope_sha256,
            'previous': asdict(author_assignment.previous) if author_assignment.previous is not None else None,
            'previous_completion_sha256': author_assignment.previous_completion_sha256,
            'workspace_root': str(owner.cfg.workspace.resolved_root().resolve(strict=True)),
            'workspace_binding': {'original_claim_id': author_assignment.claim(remote.identity).request_id,
                **{name: placement[name] for name in ('path', 'device', 'inode')}},
            'git_config_sha256': placement['git_config_sha256'],
            'prepared_tree_sha256': placement['prepared_tree_sha256']}
    else:
        data = base['assignment']
        placement = {**{name: data['workspace_binding'][name] for name in ('path', 'device', 'inode')},
            'git_config_sha256': data['git_config_sha256'], 'prepared_tree_sha256': data['prepared_tree_sha256']}
        require(base['grant_sha256'] == proof.predecessor_grant_sha256
                and data.get('previous') is None and data.get('previous_completion_sha256') is None,
                'normal_delivery_predecessor_changed')
        admission = WritableNativeAuthorAdmission(owner.project_name, issue.identifier,
            author_assignment, proof.workspace, proof.workspace_directory, proof.approved_paths, digest(placement))
    marker = (attempt.settlement_record.get('scoped_author_original') if attempt is not None else {
        'attempt_id': assignment.attempts[0], 'scope_sha256': assignment.scope_sha256,
        'workspace_sha256': admission.placement_sha256})
    require(type(marker) is dict and marker.get('attempt_id') == assignment.attempts[0]
            and marker.get('scope_sha256') == assignment.scope_sha256
            and marker.get('workspace_sha256') == admission.placement_sha256,
            'normal_delivery_original_changed')
    current = verify(composition, proof, admission)
    require((proof.claim.project, assignment.scope.key.issue_id, assignment.scope_sha256)
            == (owner.project_name, key, marker['scope_sha256'])
            and proof.workspace == owner.cfg.workspace.resolved_root().resolve(strict=True) / issue.identifier
            and proof.stage_attempts == tuple(zip(
                ('investigate', 'independent-review', 'publish'), assignment.attempts, strict=True))
            and len(assignment.attempts) == 3 and assignment.expected_grant_sha256 is None
            and assignment.first_intent_sha256 is None
            and (attempt is None or current.attempt_id == marker['attempt_id'] == assignment.attempts[0]
                 and owner.running.get(key) is attempt),
            'normal_delivery_original_changed')
    require(data.get('project', owner.project_name) == owner.project_name
            and data['attempts'] == [assignment.attempts[0]]
            and data['scope_sha256'] == assignment.scope_sha256
            and data['source'] == asdict(assignment.source)
            and data['reconstruction_sha256'] == assignment.reconstruction_sha256
            and data['workspace_binding']['path'] == str(proof.workspace),
            'normal_delivery_predecessor_changed')
    prior = composition._normal_deliveries.get(key)
    require(prior is None or (prior[1:] == (data, admission) and replace(prior[0], claim=proof.claim) == proof
                and prior[0].claim.lease.fence == proof.claim.lease.fence), 'normal_delivery_proof_changed')
    from .stokowski_cloudflare.native_composition import (
        _clean_git_environment, _verify_fresh_tree, _verify_source_checkout, workspace_recovery_digest)
    candidate = proof.candidate
    require(candidate.author_attempt_id == assignment.attempts[0]
            and candidate.workspace_directory == proof.workspace_directory
            and candidate.binding.issue_id == issue.id
            and candidate.binding.scope_sha256 == assignment.scope_sha256,
            'normal_delivery_candidate_changed')
    environment = _clean_git_environment()
    _verify_source_checkout(proof.workspace, assignment.source, data['git_config_sha256'],
        (candidate.binding.candidate, candidate.candidate_tree, candidate.binding.branch), git_env=environment)
    _verify_fresh_tree(proof.workspace, candidate.binding.candidate, git_env=environment)
    postimage = workspace_recovery_digest(proof.workspace)
    with composition._normal_delivery_lock:
        require(composition._normal_deliveries.get(key) == prior, 'normal_delivery_proof_changed')
        composition._normal_deliveries[key] = (proof, data, admission)
        composition._seen_fences[key] = current.lease.fence
        composition._private_postimages[key] = postimage
    if attempt is not None:
        attempt.native_authority_attempt_id = current.attempt_id
    return current


def lookup(composition, issue_id):
    with composition._normal_delivery_lock:
        entry = composition._normal_deliveries.get(issue_id)
    if entry is None:
        return None
    proof, base, admission = entry
    verify(composition, proof, admission)
    return proof, base


def assignment_data(composition, issue_id):
    # This is a retained configuration view only. Global installation reads
    # must not make every unrelated issue depend on one stale continuation.
    # assignment/admission selection revalidates its own exact proof separately.
    with composition._normal_delivery_lock:
        entry = composition._normal_deliveries.get(issue_id)
    if entry is None:
        return None
    proof, base, _ = entry
    stages = dict(proof.stage_attempts)
    return {**base, 'attempts': list(proof.assignment.attempts),
            'review_of': {stages['independent-review']: stages['investigate']}}


def retire(composition, issue_id, receipt):
    from .effect_authority import ReleaseReceipt
    from .stokowski_cloudflare.native_composition import _retain_handoff_original
    from .handoff_store import wire
    entry = composition._normal_deliveries.get(issue_id)
    if entry is None:
        return
    proof = entry[0]
    require(type(receipt) is ReleaseReceipt and receipt.completion.fence == proof.claim.lease.fence,
            'normal_delivery_release_changed')
    request = composition.remote.historical_release_request(receipt.completion)
    require(composition.remote.observe_release_in_realm(request, proof.installation_sha256) == receipt,
            'normal_delivery_release_unverified')
    _retain_handoff_original(proof.workspace / '.git/uif-original-effects',
        request.request_id + '.normal-delivery-retired', wire(asdict(receipt)), 16384)
    events = getattr(composition, '_foo_release_events', None)
    if events is not None:
        events.record_retired(proof, receipt)
    require(composition._normal_deliveries.get(issue_id) == entry, 'normal_delivery_proof_changed')
    with composition._normal_delivery_lock:
        require(composition._normal_deliveries.get(issue_id) == entry, 'normal_delivery_proof_changed')
        del composition._normal_deliveries[issue_id]


def advance(composition, proof, desired):
    """Advance the retained claim; never reconstruct its first-claim request."""
    from .stokowski_cloudflare.native_composition import _retain_handoff_original
    from .handoff_store import wire
    entry = composition._normal_deliveries.get(proof.assignment.scope.key.issue_id)
    require(entry is not None and entry[0] == proof, 'normal_delivery_proof_changed')
    current = verify(composition, proof, entry[2])
    attempts = proof.assignment.attempts
    require(desired in attempts[1:], 'normal_delivery_stage_not_selected')
    index = attempts.index(desired)
    require(current.attempt_id in (attempts[index - 1], desired),
            'normal_delivery_stage_order_changed')
    if current.attempt_id != desired:
        body = {'current': asdict(current.lease), 'expected_attempt_id': current.attempt_id,
                'attempt_id': desired,
                'request_id': digest({'lease': current.lease.fence.lease_id, 'attempt': desired})}
        retained = _retain_handoff_original(proof.workspace / '.git/uif-original-effects',
            body['request_id'] + '.normal-delivery-attempt', wire(body), 16384)
        if retained.created:
            try:
                composition.remote.transport.request('/v1/claim/attempt', body)
            except (OSError, ValueError, RuntimeError):
                pass  # The same current claim read below resolves a lost reply.
        observed = composition.remote.read_claim(proof.claim.project, desired, True)
        require(observed is not None and observed.attempt_id == desired
                and observed.lease.fence == current.lease.fence
                and composition.remote.verify_claim(composition.remote.identity, observed) is True,
                'normal_delivery_stage_outcome_unknown')
        current = observed
    return current


def admissions(composition, project, issue_id, scope):
    entry = lookup(composition, issue_id)
    if entry is None:
        return None
    proof, _ = entry
    require(proof.claim.project == project and proof.assignment.scope_sha256 == scope,
            'normal_delivery_scope_changed')
    attempts = dict(proof.stage_attempts)
    records = {stage: {'project': project, 'scope_sha256': scope, 'attempt': attempt,
        'read_paths': [], 'write_roots': list(proof.approved_paths) if stage == 'investigate' else []}
        for stage, attempt in proof.stage_attempts}
    records['independent-review'].update(review_of=attempts['investigate'], reviewer_project='UIF')
    # Core's own exact checkpoint permits its single prepared candidate commit.
    # It does not establish review acceptance or publication by itself.
    path = proof.workspace / '.stokowski/review-binding.json'
    if path.is_file():
        from .handoff_store import decode
        binding = decode(path.read_bytes(), limit=64000)
        candidate = binding.get('candidate')
        require(binding.get('issue_id') == issue_id and binding.get('scope_sha256') == scope
                and binding.get('kind') == 'git' and type(candidate) is str
                and re.fullmatch('[a-f0-9]{40}', candidate), 'normal_delivery_candidate_changed')
        require(binding == asdict(proof.candidate.binding), 'normal_delivery_candidate_changed')
        from .stokowski_cloudflare.native_composition import _clean_git_environment
        tree = subprocess.check_output(['git', '--no-optional-locks', '-C', str(proof.workspace),
            'rev-parse', candidate + '^{tree}'], env=_clean_git_environment(),
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3, text=True).strip()
        require(re.fullmatch('[a-f0-9]{40}', tree), 'normal_delivery_candidate_changed')
        for stage in ('independent-review', 'publish'):
            records[stage]['candidate_tree'] = tree
    return records


def current_verified_delivery(composition, issue_id):
    """Return the retained continuation with its independently verified live claim."""
    with composition._normal_delivery_lock:
        entry = composition._normal_deliveries.get(issue_id)
    if entry is None:
        return None
    proof, _, admission = entry
    current = verify(composition, proof, admission)
    with composition._normal_delivery_lock:
        require(composition._normal_deliveries.get(issue_id) == entry,
                'normal_delivery_proof_changed')
    return proof, current
