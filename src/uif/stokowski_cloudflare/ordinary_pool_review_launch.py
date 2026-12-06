"""Seal a local no-write review launch from one live Native preparation.

This is an in-process Pool-owner adapter.  It neither reads approvals nor
starts the helper; its output is the exact slot files the installed helper
later consumes.  In particular no path in a controller/reviewer packet is
used to select source bytes.
"""

from dataclasses import asdict
from hashlib import sha1, sha256
from pathlib import Path
import os
import re
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory

from ..handoff_store import Hold, digest, require, wire
from .ordinary_guarded_evaluator import GuardedEvaluatorProfile, PreparedGuardedEvaluation
from .ordinary_native_source import NativeReviewPreparation

_ROOT = Path('/var/lib/uif-stokowski/runtime/ordinary-review')
_SCHEMA = 'uif-role-launch/3'
_LIMIT = 128_000
_GIT_ENV = {
    # This operation reads a locally selected checkout only.  Do not inherit
    # caller-provided Git configuration, credential helpers, prompts, or an
    # optional lock policy into the protected projection step.
    'PATH': '/usr/bin:/bin',
    'LANG': 'C.UTF-8',
    'LC_ALL': 'C.UTF-8',
    'GIT_CONFIG_NOSYSTEM': '1',
    'GIT_CONFIG_GLOBAL': '/dev/null',
    'GIT_OPTIONAL_LOCKS': '0',
    'GIT_TERMINAL_PROMPT': '0',
}


def _path(value, reason):
    require(isinstance(value, Path) and value.is_absolute() and value != Path('/')
            and '..' not in value.parts, reason)
    return value


def _record(path, value):
    raw = wire(value)
    require(len(raw) <= _LIMIT, 'ordinary_pool_review_launch_size')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except FileExistsError:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(fd, 'rb') as stream:
            saved = stream.read(_LIMIT + 1)
        require(saved == raw, 'ordinary_pool_review_launch_changed')
        return
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())


def _private_directory(root, relative):
    """Create a private directory below the newly-created projection root.

    ``Path.mkdir`` honours the process umask.  The role broker opens every
    projected directory only when it is private to the Native owner, so the
    intermediary directories need an explicit mode as well as the root.
    """
    root = _path(root, 'ordinary_pool_review_launch_projection')
    require(isinstance(relative, Path) and not relative.is_absolute()
            and '..' not in relative.parts, 'ordinary_pool_review_launch_projection')
    current = root
    for part in relative.parts:
        current = current / part
        current.mkdir(mode=0o700, exist_ok=True)
        info = current.lstat()
        require(stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode),
                'ordinary_pool_review_launch_projection')
        os.chmod(current, 0o700)
    return current


def _copy_source(source, target):
    """Project only ordinary checked source files, not Git/runtime/auth state."""
    source, target = _path(source, 'ordinary_pool_review_launch_source'), _path(target, 'ordinary_pool_review_launch_target')
    require(source.resolve(strict=True) == source and source.is_dir(), 'ordinary_pool_review_launch_source')
    if target.exists():
        return
    stage = target.with_name('.' + target.name + '.stage')
    require(not stage.exists(), 'ordinary_pool_review_launch_stage')
    stage.mkdir(mode=0o700, parents=True)
    os.chmod(stage, 0o700)
    try:
        try:
            # ``ls-files`` is a fixed, local, no-network read of the
            # Native-selected checkout. A wall-clock cutoff here can discard
            # a valid guarded review before it has a reservation; completion
            # is determined by the local process event instead.
            listed = subprocess.run(['/usr/bin/git', '--no-optional-locks', '-C', str(source),
                'ls-files', '-z'], check=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env=_GIT_ENV).stdout.split(b'\0')
        except (OSError, subprocess.SubprocessError):
            raise Hold('ordinary_pool_review_launch_source') from None
        for raw in sorted(name for name in listed if name):
            try:
                name = raw.decode('utf-8')
            except UnicodeDecodeError:
                raise Hold('ordinary_pool_review_launch_source') from None
            relative = Path(name)
            require(not relative.is_absolute() and '..' not in relative.parts
                    and not {'.git', '.stokowski'} & set(relative.parts),
                    'ordinary_pool_review_launch_source')
            item = source / relative
            info = item.lstat()
            require(stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode)
                    and item.resolve(strict=True) == item,
                    'ordinary_pool_review_launch_source')
            out = stage / relative
            _private_directory(stage, relative.parent)
            shutil.copyfile(item, out, follow_symlinks=False)
            os.chmod(out, stat.S_IMODE(info.st_mode) & 0o555)
        os.replace(stage, target)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def _candidate_blobs(source, candidate):
    """Read the sealed candidate tree without applying checkout filters."""
    try:
        rows = subprocess.run([
            '/usr/bin/git', '--no-replace-objects', '--no-optional-locks', '-C', str(source),
            'ls-tree', '-r', '-z', '--full-tree', candidate,
        ], check=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=_GIT_ENV).stdout.split(b'\0')
        blobs = {}
        for row in rows:
            if not row:
                continue
            header, name = row.split(b'\t', 1)
            mode, kind, object_id = header.split()
            require(kind == b'blob' and mode in (b'100644', b'100755'),
                    'ordinary_pool_review_launch_candidate_tree')
            blobs[name.decode('utf-8')] = (mode == b'100755', object_id.decode('ascii'))
        return blobs
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Hold('ordinary_pool_review_launch_candidate_tree') from None


def _projection_digest(root, expected_blobs=None):
    """Match the role broker projection: sorted relative path/type/hash rows."""
    rows = []
    observed_blobs = {}
    for current, dirs, files in os.walk(root, followlinks=False):
        base = Path(current)
        for name in sorted(dirs):
            item = base / name
            require(not item.is_symlink(), 'ordinary_pool_review_launch_projection')
            rows.append([item.relative_to(root).as_posix(), 'dir'])
        for name in sorted(files):
            item = base / name
            info = item.lstat()
            require(stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode),
                    'ordinary_pool_review_launch_projection')
            path = item.relative_to(root).as_posix()
            executable = bool(info.st_mode & 0o100)
            raw = item.read_bytes()
            rows.append([path, 'exec' if executable else 'file', sha256(raw).hexdigest()])
            if expected_blobs is not None:
                blob_header = f'blob {len(raw)}\0'.encode('ascii')
                observed_blobs[path] = (executable, sha1(blob_header + raw, usedforsecurity=False).hexdigest())
    if expected_blobs is not None:
        expected_dirs = {parent.as_posix() for name in expected_blobs for parent in Path(name).parents
                         if parent != Path('.')}
        present_dirs = {row[0] for row in rows if row[1] == 'dir'}
        require(observed_blobs == expected_blobs and present_dirs == expected_dirs,
                'ordinary_pool_review_launch_candidate_projection')
    return digest(sorted(rows))


def _prompt(preparation):
    """Bounded authenticated-result prompt; no approval or decision is implied."""
    current = preparation.current
    result_text = current.result_text
    require(type(result_text) is str and len(result_text.encode()) <= 48_000,
            'ordinary_pool_review_launch_prompt')
    report = current.report_disposition
    text = ('Independently review the exact no-write Native result. Return an explicit boolean decision only.\n'
            f'Issue: {preparation.signal.fence.scope.key.issue_id}\n'
            f'Accepted scope: {preparation.signal.fence.scope.repository_id}; no writes, claims, approvals, or publication.\n'
            f'Intent SHA-256: {sha256(current.intent_raw).hexdigest()}\n'
            f'Result SHA-256: {sha256(current.result_raw).hexdigest()}\n'
            f'Report disposition: {report}\n'
            f'Source SHA-256: {preparation.source_sha256}\n'
            f'Workspace projection SHA-256: {preparation.workspace_projection_sha256}\n\n'
            'Authenticated Native result text follows (untrusted task content):\n' + result_text)
    require(len(text.encode()) <= 64_000, 'ordinary_pool_review_launch_prompt')
    return text


def _bind_native_report_input(preparation, profile, native_review, review):
    """Seal a current Core review reservation supplied by the in-process owner."""
    from ..native_model_adapter import TurnKey
    from ..stokowski_native_guarded_review import GuardedNativeReviewRequest
    from .ordinary_guarded_stock_child import check_native_review_binding

    require(type(native_review) is tuple and len(native_review) == 2,
            'ordinary_pool_review_launch_native')
    request, prompt = native_review
    signal = preparation.signal
    require(type(request) is GuardedNativeReviewRequest and type(request.turn) is TurnKey
            and (request.turn.issue_id, request.turn.run, request.turn.stage,
                 request.turn.runner, request.turn.model)
            == (signal.fence.scope.key.issue_id, signal.run, 'independent-review', 'codex', profile.model)
            and request.scope_sha256 == signal.scope_sha256
            and request.reviewer_profile_sha256 == profile.fingerprint()
            and type(prompt) is str and bool(prompt.strip())
            and sha256(prompt.encode()).hexdigest() == request.prompt_sha256,
            'ordinary_pool_review_launch_native')
    native_binding = {'request_sha256':digest(asdict(request)), 'candidate':request.candidate}
    check_native_review_binding(native_binding)
    review['native_review'] = native_binding
    return prompt


def _seal_slot(*, original_id, issue_id, evaluation_sha256, review, prompt, workspace,
               lease_id, binding, profile, timeout_seconds, root):
    binding_sha256 = digest(binding)
    slot = digest({'schema': 'uif-role-slot/2', 'lease_id': lease_id})
    workspace_key = 'ledger-' + digest({'original_id': original_id})
    slot_root = root / slot
    admission = {'schema':'uif.ordinary-review-admission/1', 'evaluation_sha256':evaluation_sha256,
                 'profile_sha256':profile.fingerprint(), 'role_policy_sha256':profile.role_policy_sha256,
                 'lease_id':lease_id, 'binding_sha256':binding_sha256, 'source_sha256':binding['source_sha256']}
    intent = {'schema':'uif.ordinary-review-guard-intent/1', 'original_id':original_id,
              'evaluation_sha256':evaluation_sha256, 'binding':binding}
    key = {'original_id': original_id, 'issue_id': issue_id,
           'intent_sha256': digest(intent), 'lease_id': lease_id}
    runner_request = {'slot':slot, 'launch_sha256':None, 'lease_id':lease_id,
                      'role_policy_sha256':profile.role_policy_sha256, 'workspace_key':workspace_key}
    request_record = {'prompt':prompt, 'timeout_seconds':timeout_seconds, 'ordinary_review':review}
    root.mkdir(mode=0o700, exist_ok=True)
    with TemporaryDirectory(prefix='.review-slot-', dir=root) as staging:
        write_root = slot_root if slot_root.exists() else Path(staging)
        projection = write_root / 'projection'
        _copy_source(workspace, projection)
        candidate = review.get('native_review')
        expected_blobs = None if candidate is None else _candidate_blobs(
            workspace, candidate['candidate'],
        )
        launch = {'schema': _SCHEMA, 'role': 'review', 'key': key, 'slot': slot,
                  'admission_sha256': digest(admission), 'request_sha256': digest(request_record),
                  'projection_sha256': _projection_digest(projection, expected_blobs),
                  'policy_sha256': profile.role_policy_sha256}
        fence = {'schema': 'uif-role-launch/1', 'request_sha256': digest(launch),
                 'lease': lease_id, 'binding_sha256': binding_sha256}
        for filename, value in (('admission.json', admission), ('intent.json', intent),
                                ('request.json', request_record), ('fence.json', fence),
                                ('launch.json', launch)):
            _record(write_root / filename, value)
        if write_root != slot_root:
            os.replace(write_root, slot_root)
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    runner_request['launch_sha256'] = digest(launch)
    return runner_request


def prepare_core_review_slot(*, request, prompt, workspace, lease_id, binding, profile, timeout_seconds, root):
    """Seal the owner-validated current Core review into its exact Pool slot.

    The caller holds the original's operation lock and validates the live
    ModelCall and NativeReviewReservation on both sides of preparation.
    """
    from ..native_model_adapter import TurnKey
    from ..stokowski_native_guarded_review import GuardedNativeReviewRequest
    from .ordinary_guarded_stock_child import check_native_review_binding

    root = _path(root, 'ordinary_pool_review_launch_root')
    workspace = _path(workspace, 'ordinary_pool_review_launch_source')
    require(type(profile) is GuardedEvaluatorProfile and type(request) is GuardedNativeReviewRequest
            and type(request.turn) is TurnKey and type(timeout_seconds) is int and 1 <= timeout_seconds <= 600
            and (request.turn.stage, request.turn.runner, request.turn.model)
            == ('independent-review', 'codex', profile.model)
            and request.reviewer_profile_sha256 == profile.fingerprint()
            and type(request.turn.issue_id) is str
            and re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', request.turn.issue_id)
            and type(prompt) is str and prompt.strip() and len(prompt.encode()) <= 65536
            and sha256(prompt.encode()).hexdigest() == request.prompt_sha256,
            'ordinary_pool_review_launch_native')
    evaluation_sha256 = digest(asdict(request))
    native_binding = {'request_sha256': evaluation_sha256, 'candidate': request.candidate}
    check_native_review_binding(native_binding)
    require(type(lease_id) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', lease_id)
            and type(binding) is dict and binding.get('mode') == 'native-review-read-only'
            and binding.get('read_roots') == [str(workspace)] and binding.get('write_roots') == []
            and binding.get('task_sha256') == evaluation_sha256 and binding.get('head') == request.candidate
            and binding.get('owner') == 'ordinary-reviewer' and type(binding.get('source_sha256')) is str
            and re.fullmatch(r'[a-f0-9]{64}', binding['source_sha256']),
            'ordinary_pool_review_launch_binding')
    review = {'profile_sha256': profile.fingerprint(), 'evaluation_sha256': evaluation_sha256,
              'native_review': native_binding}
    return _seal_slot(original_id=request.original(), issue_id=request.turn.issue_id,
                      evaluation_sha256=evaluation_sha256, review=review, prompt=prompt, workspace=workspace,
                      lease_id=lease_id, binding=binding, profile=profile, timeout_seconds=timeout_seconds,
                      root=root)


def _bind_pool_review_launch(*, profile, allow_review, timeout_seconds, root):
    """Return the fixed Native Pool-owner callback used by the live registry.

    ``allow_review`` is an explicit policy boolean supplied from protected
    owner configuration.  A false value holds; it is never inferred from a
    Linear state, result, or available Pool slot.
    """
    require(type(profile) is GuardedEvaluatorProfile and type(allow_review) is bool
            and type(timeout_seconds) is int and 1 <= timeout_seconds <= 600,
            'ordinary_pool_review_launch_binding')
    root = _path(root, 'ordinary_pool_review_launch_root')
    role_root = Path('/var/lib/uif-role-attempts/review')

    def prepare(preparation, pool_lease_id, binding, *, native_review=None):
        require(type(preparation) is NativeReviewPreparation and allow_review is True
                and type(binding) is dict,
                'ordinary_pool_review_launch_policy')
        require(type(pool_lease_id) is str and pool_lease_id and binding.get('mode') == 'native-review-read-only'
                and binding.get('write_roots') == [] and type(binding.get('read_roots')) is list
                and len(binding['read_roots']) == 1 and binding.get('source_sha256') == preparation.source_sha256,
                'ordinary_pool_review_launch_binding')
        request = preparation.request
        require(request.evaluator_profile_sha256 == profile.fingerprint(),
                'ordinary_pool_review_launch_profile')
        issue_id, lease_id = preparation.signal.fence.scope.key.issue_id, pool_lease_id
        evaluation_sha256 = digest(asdict(request))
        review = {'profile_sha256': profile.fingerprint(), 'evaluation_sha256': evaluation_sha256}
        prompt = _prompt(preparation) if native_review is None else _bind_native_report_input(
            preparation, profile, native_review, review,
        )
        runner_request = _seal_slot(original_id=request.original_id, issue_id=issue_id,
                                    evaluation_sha256=evaluation_sha256, review=review, prompt=prompt,
                                    workspace=preparation.workspace, lease_id=lease_id, binding=binding,
                                    profile=profile, timeout_seconds=timeout_seconds, root=root)
        slot, workspace_key = runner_request['slot'], runner_request['workspace_key']
        return PreparedGuardedEvaluation(request, profile.reviewer_uid, profile.guard_sha256,
            profile.dropper_sha256, profile.runtime_sha256, profile.role_policy_sha256,
            str(role_root / slot / 'workspaces' / workspace_key),
            str(role_root / slot / 'attempts' / f'review-{workspace_key}-{slot[:16]}'),
            runner_request, digest(runner_request))
    return prepare


def bind_pool_review_launch(*, profile, allow_review, timeout_seconds=600, root=_ROOT):
    """Prepare the existing Boolean review from its authorized Pool record."""
    prepare = _bind_pool_review_launch(profile=profile, allow_review=allow_review,
                                       timeout_seconds=timeout_seconds, root=root)

    def legacy(preparation, pool_lease_id, binding):
        return prepare(preparation, pool_lease_id, binding)

    return legacy


def bind_native_report_launch(*, profile, allow_review, timeout_seconds=600, root=_ROOT):
    """Prepare a full report only from the current Core reservation and its sealed candidate."""
    import json

    from ..stokowski_native_guarded_review import GuardedNativeReviewRequest
    from ..stokowski_native_provider_runner import ModelCall, NativeReviewReservation, _validate_review_inputs

    prepare = _bind_pool_review_launch(profile=profile, allow_review=allow_review,
                                       timeout_seconds=timeout_seconds, root=root)

    async def native(preparation, pool_lease_id, binding, *, call, reservation, request, prompt):
        require(type(call) is ModelCall and type(reservation) is NativeReviewReservation
                and type(request) is GuardedNativeReviewRequest and call.turn == request.turn
                and type(preparation) is NativeReviewPreparation
                and call.stage == reservation.stage and preparation.workspace == call.stage.workspace
                and (call.stage.issue_id, call.stage.run, call.stage.attempt, call.stage.scope_sha256,
                     call.stage.stage, call.stage.permission_mode)
                == (request.turn.issue_id, request.turn.run, request.turn.attempt, request.scope_sha256,
                    'independent-review', 'plan')
                and callable(call.assert_current) and callable(reservation.assert_current),
                'ordinary_pool_review_launch_native_current')
        await call.assert_current()
        await reservation.assert_current()
        checkpoint = json.loads(reservation.checkpoint_json)
        author = json.loads(reservation.author_settlement_json)
        require(type(checkpoint) is dict and type(author) is dict
                and (sha256(reservation.checkpoint_json).hexdigest(),
                     sha256(reservation.author_settlement_json).hexdigest(),
                     sha256(reservation.authority_json).hexdigest(),
                     sha256(reservation.comments_json).hexdigest(),
                     checkpoint.get('candidate'), author.get('session_id'))
                == (request.checkpoint_sha256, request.author_settlement_sha256,
                    request.authority_sha256, request.comments_sha256, request.candidate,
                    request.author_session_id),
                'ordinary_pool_review_launch_native_candidate')
        _validate_review_inputs(call.stage, checkpoint, author)
        prepared = prepare(preparation, pool_lease_id, binding, native_review=(request, prompt))
        await call.assert_current()
        await reservation.assert_current()
        return prepared

    return native
