"""Reuse one authenticated native source-free checkpoint without rewriting it."""
import asyncio
from dataclasses import asdict
from functools import wraps
from hashlib import sha256
from inspect import getsource
import os
from pathlib import Path
import re
import stat

from ..effect_authority import pinned_sha
from ..handoff_store import decode, digest, require


_SOURCE_FREE_CHECKPOINT_SHA256 = 'cfcd679a162dfde86351f9ddc002a9d8b8e8e6b29b15548baf7efceee0d708b1'


def install_checkpoint_reuse(publication, composition):
    original = publication.source_free_checkpoint
    require(not getattr(original, '_uif_checkpoint_reuse', False), 'authority_checkpoint_already_installed')
    try:
        qualified = not hasattr(original, '__wrapped__') and sha256(getsource(original).encode()).hexdigest() == _SOURCE_FREE_CHECKPOINT_SHA256
    except (OSError, TypeError):
        qualified = False

    @wraps(original)
    def checkpoint(path, issue, run, comments):
        pair = composition._running.get()
        if pair is None:
            return original(path, issue, run, comments)
        grant, claim = pair
        item = composition.installation()['assignments'].get(issue.id, {})
        author = item.get('review_of', {}).get(claim.attempt_id)
        mark = item.get('fresh_assessment')
        if mark is None or author != mark['attempt_id'].removesuffix('-assess') + '-investigate':
            return original(path, issue, run, comments)
        require(qualified, 'authority_checkpoint_native_source')
        context = composition._review_checkpoint_context.get()
        require(context is not None, 'authority_checkpoint_native_owner')
        return reuse_checkpoint(publication, composition, context, pair, item, Path(path), issue, run, comments)

    checkpoint._uif_checkpoint_reuse = True
    publication.source_free_checkpoint = checkpoint


def reuse_checkpoint(publication, composition, context, pair, item, path, issue, run, comments):
    """Read the exact binding committed by typed authority evidence; never save."""
    owner, selected_issue, record = context
    grant, selected_claim = pair
    author = item.get('review_of', {}).get(selected_claim.attempt_id)
    require(type(author) is str, 'authority_checkpoint_native_owner')
    reviewer = author + '-auto-review'
    item_sha = digest(item)
    task = asyncio.current_task()
    selected_attempt = owner.running.get(issue.id)

    def verify_owner():
        attempt = owner.running.get(issue.id)
        require(selected_issue.id == issue.id and selected_issue.identifier == issue.identifier
                and publication.scope(selected_issue) == publication.scope(issue)
                and owner.project_name == 'OffMenu'
                and type(run) is int and run > 0 and owner._issue_state_runs.get(issue.id, 1) == run
                and owner._issue_current_state.get(issue.id) == 'independent-review'
                and isinstance(task, asyncio.Task) and asyncio.current_task() is task
                and not task.done() and not task.cancelling() and owner._tasks.get(issue.id) is task
                and attempt is selected_attempt and attempt is not None and attempt.state_name == 'independent-review'
                and getattr(attempt, 'workers_ai_review', None) is record
                and issue.id in owner.claimed and issue.id not in owner.completed
                and issue.id not in owner._pending_gates and issue.id not in getattr(owner, '_terminal_observed', {})
                and owner.pool is not None and not owner.pool.is_paused(owner.project_name)
                and record.get('attempt') == selected_claim.attempt_id == reviewer
                and record.get('review_of') == author and record.get('reviewer_project') == 'UIF'
                and reviewer in grant.attempts and author in grant.attempts
                and selected_claim.lease.fence.scope == grant.scope
                and selected_claim.lease.fence.source == grant.source
                and selected_claim.lease.fence.coordinator_epoch == grant.expected_coordinator_epoch
                and record.get('scope_sha256') == grant.scope_sha256 == publication.scope(issue)
                and grant.scope.key.issue_id == issue.id
                and digest(composition.installation()['assignments'].get(issue.id)) == item_sha
                and composition._running.get() == pair,
                'authority_checkpoint_native_owner')
        info = path.lstat()
        require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700
                and stat.S_ISDIR(info.st_mode), 'authority_checkpoint_custody')
        require(composition.verify_workspace(owner, issue, grant) == path
                and publication.source_free_clean(path), 'authority_checkpoint_source_changed')
        current = composition.current(issue.id)
        require(current.attempt_id == reviewer and current.lease.fence == selected_claim.lease.fence
                and composition.remote.clock().timestamp() < current.lease.expires_at,
                'authority_checkpoint_current_claim')
        # Claim readback can yield to a control change. Check the selected local custody again.
        require(owner.running.get(issue.id) is selected_attempt and owner._tasks.get(issue.id) is task
                and not task.done() and not task.cancelling() and issue.id in owner.claimed
                and issue.id not in owner.completed and issue.id not in owner._pending_gates
                and issue.id not in getattr(owner, '_terminal_observed', {})
                and not owner.pool.is_paused(owner.project_name)
                and digest(composition.installation()['assignments'].get(issue.id)) == item_sha,
                'authority_checkpoint_native_owner')
        require(composition.verify_workspace(owner, issue, grant) == path
                and publication.source_free_clean(path), 'authority_checkpoint_source_changed')
        return current

    current = verify_owner()
    from .native_composition import workspace_recovery_digest
    require(composition._seen_fences.get(issue.id) == current.lease.fence
            and composition._private_postimages.get(issue.id) == workspace_recovery_digest(path),
            'authority_checkpoint_private_preimage')
    proof = composition.remote.transport.request('/v1/review/read', {
        'current':asdict(current.lease), 'review_attempt_id':reviewer, 'author_attempt_id':author})
    candidate = proof.get('candidate')
    require(proof.get('checkpoint_kind') == 'source-free-binding/1'
            and proof.get('fence') == asdict(current.lease.fence) and type(candidate) is dict
            and candidate.get('kind') == 'uif.native-review-candidate/1'
            and candidate.get('issue_id') == issue.id and candidate.get('scope_sha256') == grant.scope_sha256
            and candidate.get('source') == asdict(grant.source) and candidate.get('candidate_tree') is None
            and 'candidate_tree' in candidate and 'source_candidate_sha256' not in candidate
            and author not in item.get('source_overlays', {})
            and candidate.get('author_attempt_id') == author and candidate.get('review_attempt_id') == reviewer
            and proof.get('candidate_sha256') == digest(candidate), 'authority_checkpoint_expected_binding')
    pinned_sha(proof.get('checkpoint_receipt_sha256'))
    require(publication.BINDING == Path('.stokowski/review-binding.json')
            and path.resolve(strict=True) == path, 'authority_checkpoint_path')
    def validate_binding(raw):
        require(len(raw) <= 8192 and sha256(raw).hexdigest() == proof['checkpoint_receipt_sha256'],
                'authority_checkpoint_bytes_changed')
        binding = decode(raw, limit=8192)
        invocation = binding.get('invocation')
        require(type(invocation) is str and re.fullmatch(r'[0-9a-f]{32}', invocation)
                and binding == {'issue':issue.identifier, 'issue_id':issue.id, 'state':'independent-review',
                    'run':run, 'scope_sha256':grant.scope_sha256, 'kind':'source-free', 'candidate':issue.id,
                    'invocation':invocation, 'human_context_sha256':publication.human_context(comments)},
                'authority_checkpoint_binding_changed')
        return binding

    directory = path / '.stokowski'
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o002,
                'authority_checkpoint_custody')
        try:
            stream_fd = os.open('review-binding.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
        except FileNotFoundError:
            from .native_composition import _handoff_directory, _retained_handoff_bytes
            request_id = digest({'kind':'uif.native-review-bind/1', 'fence':asdict(current.lease.fence),
                                 'review_attempt_id':reviewer})
            with _handoff_directory(path / '.git/uif-original-effects') as journal:
                prepared = _retained_handoff_bytes(journal, request_id + '.review-checkpoint', 8192)
            validate_binding(prepared)
            retain_prepared_checkpoint(path, prepared, verify_owner)
            stream_fd = os.open('review-binding.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
        with os.fdopen(stream_fd, 'rb') as stream:
            file_info = os.fstat(stream.fileno())
            require(stat.S_ISREG(file_info.st_mode) and file_info.st_uid == os.geteuid()
                    and file_info.st_nlink == 1 and not file_info.st_mode & 0o002,
                    'authority_checkpoint_custody')
            raw = stream.read(8193)
        linked = directory.lstat()
        require((linked.st_dev, linked.st_ino) == (info.st_dev, info.st_ino), 'authority_checkpoint_custody')
    finally:
        os.close(fd)
    binding = validate_binding(raw)
    verify_owner()
    final_directory = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        final_directory_info = os.fstat(final_directory)
        require((final_directory_info.st_dev, final_directory_info.st_ino) == (info.st_dev, info.st_ino),
                'authority_checkpoint_custody')
        final_fd = os.open('review-binding.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                dir_fd=final_directory)
        with os.fdopen(final_fd, 'rb') as stream:
            final_info = os.fstat(stream.fileno())
            require((final_info.st_dev, final_info.st_ino, final_info.st_uid, final_info.st_mode, final_info.st_nlink)
                    == (file_info.st_dev, file_info.st_ino, file_info.st_uid, file_info.st_mode, file_info.st_nlink)
                    and stream.read(8193) == raw, 'authority_checkpoint_bytes_changed')
    finally:
        os.close(final_directory)
    require(composition._seen_fences.get(issue.id) == current.lease.fence
            and not task.cancelling() and owner.running.get(issue.id) is selected_attempt
            and owner._tasks.get(issue.id) is task and issue.id in owner.claimed
            and issue.id not in owner.completed and not owner.pool.is_paused(owner.project_name),
            'authority_checkpoint_postimage_fence')
    composition._private_postimages[issue.id] = workspace_recovery_digest(path)
    return binding


def retain_prepared_checkpoint(path, exact_bytes, verify_before_publish):
    """Retain one native BINDING below an existing private workspace, never replace.

    The caller verifies its stable same-fence control original before publication.
    The return value is the existing private-original path and exact byte digest.
    """
    import json
    from .native_composition import _publish_private_original, _retained_handoff_bytes, _RetainedHandoffOriginal

    path = Path(path)
    require(type(exact_bytes) is bytes and 0 < len(exact_bytes) <= 8192
            and callable(verify_before_publish), 'authority_checkpoint_preparation_input')
    binding = decode(exact_bytes, limit=8192)
    require(set(binding) == {'issue', 'issue_id', 'state', 'run', 'scope_sha256', 'kind',
                'candidate', 'invocation', 'human_context_sha256'}
            and binding['kind'] == 'source-free' and binding['state'] == 'independent-review'
            and type(binding['run']) is int and binding['run'] > 0
            and type(binding['invocation']) is str and re.fullmatch(r'[0-9a-f]{32}', binding['invocation'])
            and binding['candidate'] == binding['issue_id']
            and exact_bytes == (json.dumps(binding, sort_keys=True, indent=2)+'\n').encode(),
            'authority_checkpoint_preparation_binding')
    pinned_sha(binding['scope_sha256'])
    pinned_sha(binding['human_context_sha256'])
    verify_before_publish()
    info = path.lstat()
    require(path.is_absolute() and path.resolve(strict=True) == path
            and stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o700, 'authority_checkpoint_preparation_custody')
    directory = path / '.stokowski'
    require(directory.resolve(strict=True) == directory, 'authority_checkpoint_preparation_custody')
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = os.fstat(fd)
        require(before.st_uid == os.geteuid() and not before.st_mode & 0o022,
                'authority_checkpoint_preparation_custody')
        try:
            _publish_private_original(fd, 'review-binding.json', exact_bytes,
                    prefix='.review-checkpoint-', before_publish=verify_before_publish)
        except FileExistsError:
            pass
        require(_retained_handoff_bytes(fd, 'review-binding.json', 8192) == exact_bytes,
                'authority_checkpoint_preparation_original_changed')
        verify_before_publish()
        linked = directory.lstat()
        require((linked.st_dev, linked.st_ino, linked.st_uid, linked.st_mode)
                == (before.st_dev, before.st_ino, before.st_uid, before.st_mode),
                'authority_checkpoint_preparation_custody')
        os.fsync(fd)
    finally:
        os.close(fd)
    return _RetainedHandoffOriginal(directory / 'review-binding.json', sha256(exact_bytes).hexdigest())
