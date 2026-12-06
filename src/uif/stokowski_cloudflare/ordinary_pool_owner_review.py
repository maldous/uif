"""Durable Pool-owner preparation for authenticated ordinary no-write reviews."""

import asyncio
from contextlib import closing
from dataclasses import asdict, dataclass
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import re
import sqlite3
import stat

from ..handoff_store import Hold, decode, digest, require, wire
from .ordinary_guarded_evaluator import GuardedEvaluatorProfile, PreparedGuardedEvaluation
from .native_composition import (
    _handoff_directory, _publish_private_original, _retain_handoff_original, _retained_handoff_bytes,
)
from .ordinary_native_source import NativeReviewPreparation
from .ordinary_review_evidence import ProtectedOrdinaryResult
from .ordinary_review_generation import CoreReviewGenerationCustody, validate_generation
from .ordinary_review_journal import ReviewCustody, verified_review_verdict
from .ordinary_review_worker import ReviewEvaluationRequest

_SCHEMA = 'uif.ordinary-pool-review-preparation/1'
_CORE_SCHEMA = 'uif.current-core-pool-review/1'
_GENERATIONAL = 'uif.current-core-pool-review/2'
_GENERATION = 'core-owner-generation.json'
_RETIREMENT = 'core-owner-retirement.json'
_AUTHOR_SETTLEMENT = '.core-author-settlement'
_CHECKPOINT = '.core-checkpoint'
# Match the sizes accepted by Core's protected publication/settlement reader.
_AUTHOR_SETTLEMENT_LIMIT = 1024 * 1024
_CHECKPOINT_LIMIT = 64 * 1024
_LIMIT = 128 * 1024


@dataclass(frozen=True)
class OrdinaryReviewSource:
    """An already-authenticated source view, never a caller-selected path."""
    workspace: Path
    source_sha256: str  # Native projection digest, not SourcePin.tree.
    head: str
    branch: str

    def __post_init__(self):
        require(isinstance(self.workspace, Path) and self.workspace.is_absolute()
                and self.workspace != Path('/') and '..' not in self.workspace.parts
                and len(self.source_sha256) == 64 and all(type(v) is str and v for v in
                (self.source_sha256, self.head, self.branch)),
                'ordinary_pool_review_source')


@dataclass(frozen=True)
class OrdinaryPoolReviewTrust:
    """Installed Pool/capacity/policy inputs, outside every review request."""
    owner_uid: int
    pool_root: Path
    capacity: dict
    provider: dict
    host: dict
    resources: dict
    role_policy_sha256: str
    profile_sha256: str
    reviewer_uid: int
    operation_root: Path

    def __post_init__(self):
        require(type(self.owner_uid) is int and type(self.reviewer_uid) is int
                and self.owner_uid != self.reviewer_uid and isinstance(self.pool_root, Path)
                and self.pool_root.is_absolute() and self.pool_root != Path('/')
                and isinstance(self.operation_root, Path) and self.operation_root.is_absolute()
                and self.operation_root != Path('/')
                and type(self.capacity) is dict and type(self.resources) is dict
                and callable(self.provider) and callable(self.host)
                and all(type(v) is str and len(v) == 64 for v in
                        (self.role_policy_sha256, self.profile_sha256)), 'ordinary_pool_review_trust')


def lease_id(request):
    require(type(request) is ReviewEvaluationRequest, 'ordinary_pool_review_request')
    value = 'ordinary-review-' + digest({'schema': _SCHEMA, 'original_id': request.original_id})
    require(len(value) == 80, 'ordinary_pool_review_lease')
    return value


def _prepared(value, request):
    try:
        require(value['evaluation'] == asdict(request), 'ordinary_pool_review_prepared')
        result = PreparedGuardedEvaluation(request, value['reviewer_uid'], value['guard_sha256'],
            value['dropper_sha256'], value['runtime_sha256'], value['role_policy_sha256'],
            value['workspace'], value['directory'], value['runner_request'], value['runner_request_sha256'])
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_pool_review_prepared') from None
    require(asdict(result) == value, 'ordinary_pool_review_prepared')
    return result


class OrdinaryPoolReviewOwner:
    """Prepare once, observe/recover many times under the existing owner fence.

    The bound source and launch adapters are role-local installed code. Their
    signatures contain the exact request/current values only; no user can
    provide a command, path, Pool identity, policy, or lease.
    """
    def __init__(self, *, custody, trust, record_root, pool_class, prepare_launch,
                 admission_errors=(), core_profile=None, core_route=None, core_provider=None,
                 core_timeout_seconds=None, core_slot_root=None, core_generation=None):
        require(type(custody) is ReviewCustody and type(trust) is OrdinaryPoolReviewTrust
                and isinstance(record_root, Path) and record_root.is_absolute() and record_root != Path('/')
                and callable(pool_class) and callable(prepare_launch)
                and isinstance(admission_errors, tuple)
                and all(isinstance(error, type) and issubclass(error, Exception)
                        for error in admission_errors)
                and custody.reviewer_uid == trust.reviewer_uid, 'ordinary_pool_review_binding')
        self.custody, self.trust, self.root = custody, trust, record_root
        self.pool_class, self.prepare_launch = pool_class, prepare_launch
        self.admission_errors, self._fences = admission_errors, {}
        require(core_generation is None or (type(core_generation) is CoreReviewGenerationCustody
                and core_route is not None and trust.owner_uid == 1000), 'ordinary_core_generation_binding')
        self._core_generation = core_generation
        self._core_pid, self._core_route = os.getpid(), core_route
        if any(value is not None for value in (core_profile, core_route, core_provider,
                                                core_timeout_seconds, core_slot_root)):
            from ..provider_pool import ProviderRoute

            require(type(core_profile) is GuardedEvaluatorProfile
                    and type(core_route) is ProviderRoute and callable(core_provider)
                    and core_profile.fingerprint() == trust.profile_sha256
                    and core_profile.role_policy_sha256 == trust.role_policy_sha256
                    and core_profile.reviewer_uid == trust.reviewer_uid and custody.native_uid == trust.owner_uid
                    and (core_route.provider, core_route.client, core_route.repository,
                         core_route.roles, core_route.model) ==
                        ('codex', 'codex', 'maldous/uif', frozenset({'review'}), core_profile.model)
                    and all(type(pin) is str and re.fullmatch(r'[a-f0-9]{64}', pin) for pin in
                            (core_route.account_sha256, core_route.credential_epoch_sha256,
                             core_route.client_build_sha256, core_route.adapter_route_sha256))
                    and type(core_timeout_seconds) is int and 1 <= core_timeout_seconds <= 600
                    and isinstance(core_slot_root, Path) and core_slot_root.is_absolute()
                    and core_slot_root != Path('/') and core_slot_root.resolve() == core_slot_root,
                    'ordinary_core_review_enrollment')
            self._core_profile, self._core_provider = core_profile, core_provider
            self._core_timeout, self._core_slots = core_timeout_seconds, core_slot_root
        self._core_preparing = set()
        self._core_calls = {}
        self._core_lifetime = object()

    def _path(self, request):
        require(type(request) is ReviewEvaluationRequest
                and request.original_id == digest({'schema':'uif.ordinary-review-run/1',
                    'signal':asdict(request.signal)}), 'ordinary_pool_review_original')
        return self.root / (request.original_id + '.json')

    def _hold_fence(self, original):
        prior = self._fences.get(original)
        if prior is not None:
            return prior
        root = self.trust.operation_root
        info = root.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == self.trust.owner_uid
                and stat.S_IMODE(info.st_mode) == 0o700, 'ordinary_pool_review_fence')
        path = root / (original + '.lock')
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            meta = os.fstat(fd)
            require(stat.S_ISREG(meta.st_mode) and meta.st_uid == self.trust.owner_uid
                    and meta.st_nlink == 1 and stat.S_IMODE(meta.st_mode) == 0o600,
                    'ordinary_pool_review_fence')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            os.close(fd); raise
        self._fences[original] = fd
        return fd

    def _release_fence(self, original):
        self._core_calls.pop(original, None)
        fd = self._fences.pop(original, None)
        if fd is None:
            return False
        try: fcntl.flock(fd, fcntl.LOCK_UN)
        finally: os.close(fd)
        return True

    def _current(self, request, current):
        require(type(request) is ReviewEvaluationRequest and type(current) is ProtectedOrdinaryResult
                and current.retained_signal == request.signal
                and request.evaluator_profile_sha256 == self.trust.profile_sha256,
                'ordinary_pool_review_current')
        self._path(request)
        pins = asdict(verified_review_verdict(self.custody, current, verdict=False)); del pins['accepted']
        require(digest(pins) == request.evidence_sha256, 'ordinary_pool_review_current')

    def _read(self, request):
        name = self._path(request).name
        try:
            with _handoff_directory(self.root) as fd:
                raw = _retained_handoff_bytes(fd, name, _LIMIT)
        except FileNotFoundError:
            return None
        item = decode(raw, limit=_LIMIT)
        require(raw == wire(item) and type(item) is dict and set(item) ==
                {'schema', 'request', 'lease_id', 'binding', 'prepared'} and item['schema'] == _SCHEMA
                and item['request'] == asdict(request) and item['lease_id'] == lease_id(request),
                'ordinary_pool_review_record')
        return item, _prepared(item['prepared'], request)

    def lookup(self, request):
        """Read only the exact durable prepared original; never admits Pool."""
        require(type(request) is ReviewEvaluationRequest, 'ordinary_pool_review_request')
        saved = self._read(request)
        return None if saved is None else saved[1]

    def _persist(self, request, lease, binding, prepared):
        raw = wire({'schema': _SCHEMA, 'request': asdict(request), 'lease_id': lease,
                    'binding': binding, 'prepared': asdict(prepared)})
        _retain_handoff_original(self.root, self._path(request).name, raw, _LIMIT)
        return prepared

    def prepare(self, preparation):
        """Prepare only the exact in-process Native preparation object."""
        require(type(preparation) is NativeReviewPreparation, 'ordinary_pool_review_preparation')
        request, current = preparation.request, preparation.current
        source = OrdinaryReviewSource(preparation.workspace, preparation.source_sha256,
                                      preparation.source.head, preparation.source.branch)
        self._current(request, current)
        saved = self._read(request)
        if saved is not None: return saved[1]
        require(os.getuid() == os.geteuid() == self.trust.owner_uid, 'ordinary_pool_review_owner')
        self._hold_fence(request.original_id)
        try:
            self._current(request, current)
            saved = self._read(request)
            if saved is not None: return saved[1]
            lease = lease_id(request)
            require(type(source) is OrdinaryReviewSource and source.workspace.is_dir(),
                    'ordinary_pool_review_source')
            binding = {'branch':source.branch, 'head':source.head, 'owner':'ordinary-reviewer',
                'write_roots':[], 'resources':self.trust.resources,
                'task_sha256':digest(asdict(request)), 'mode':'native-review-read-only',
                'read_roots':[str(source.workspace)], 'source_sha256':source.source_sha256}
            # Seal before capacity mutation. On a transient provider failure
            # no Pool row was created and the held fence is closed below.
            prepared = self.prepare_launch(preparation, lease, binding)
            require(type(prepared) is PreparedGuardedEvaluation and prepared.evaluation == request
                    and prepared.reviewer_uid == self.trust.reviewer_uid
                    and prepared.role_policy_sha256 == self.trust.role_policy_sha256,
                    'ordinary_pool_review_launch')
            try:
                admitted = self.pool_class(self.trust.pool_root, self.trust.capacity).admit(
                    lease, binding, self.trust.provider(), self.trust.host())
            except self.admission_errors as error:
                # The installed Pool is the authority for capacity and source
                # admission.  Its explicit refusal is a recoverable hold of
                # this original, not a transport crash or a substitute claim.
                raise Hold('ordinary_pool_review_pool_admission') from error
            require(type(admitted) is dict and admitted.get('id') == lease
                    and admitted.get('binding') == binding and admitted.get('fingerprint') == digest(binding)
                    and admitted.get('status') == 'running' and admitted.get('reused') in (False, True),
                    'ordinary_pool_review_admission')
            return self._persist(request, lease, binding, prepared)
        except BaseException:
            # No helper has started until a durable record exists; a failed
            # pre-admission stage cannot retain a Native operation lock.
            self._release_fence(request.original_id)
            raise

    def settle(self, request, terminal):
        saved = self._read(request)
        require(saved is not None, 'ordinary_pool_review_settle')
        record, prepared = saved
        outcome = self._terminal_outcome(terminal, prepared.runner_request['launch_sha256'])
        self.pool_class(self.trust.pool_root, self.trust.capacity).finish(record['lease_id'], True, outcome)
        self._release_fence(request.original_id)

    @staticmethod
    def _terminal_outcome(terminal, launch_sha256):
        require(type(terminal) is dict and set(terminal) == {
            'state', 'request_sha256', 'receipt_sha256', 'exit_code', 'terminal'},
            'ordinary_pool_review_settle')
        state, exit_code, observed = terminal['state'], terminal['exit_code'], terminal['terminal']
        require(((state == 'exited-clean' and type(exit_code) is int)
                    or (state == 'refused-before-fork' and exit_code is None))
                and terminal['request_sha256'] == launch_sha256
                and type(observed) is dict and observed.get('state') == state
                and observed.get('request') == terminal['request_sha256']
                and observed.get('exit_code') == exit_code
                and digest(observed) == terminal['receipt_sha256'],
                'ordinary_pool_review_settle')
        return 'succeeded' if state == 'exited-clean' and exit_code == 0 else 'failed'

    def _core_original(self, request, route):
        from ..native_model_adapter import TurnKey
        from ..provider_pool import ProviderRoute
        from ..stokowski_native_guarded_review import GuardedNativeReviewRequest

        require(type(route) is ProviderRoute and route == self._core_route
                and type(request) is GuardedNativeReviewRequest and type(request.turn) is TurnKey
                and (request.reviewer_account_sha256, request.reviewer_profile_sha256,
                     request.turn.runner, request.turn.model, request.turn.stage)
                == (route.account_sha256, self.trust.profile_sha256, route.client, route.model,
                    'independent-review')
                and os.getpid() == self._core_pid and os.getuid() == os.geteuid() == self.trust.owner_uid,
                'ordinary_core_review_original')
        return request.original()

    def _core_read(self, original, suffix, *, limit=_LIMIT):
        try:
            with _handoff_directory(self.root) as fd:
                return _retained_handoff_bytes(fd, original + suffix, limit)
        except FileNotFoundError:
            return None

    def _core_record(self, original, request, route):
        raw = self._core_read(original, '.core-review')
        if raw is None:
            return None
        item = decode(raw, limit=_LIMIT)
        keys = {'schema', 'request', 'route', 'lease_id', 'binding', 'runner_request'}
        if item.get('schema') == _GENERATIONAL:
            keys.add('generation_sha256')
        require(raw == wire(item) and set(item) == keys and item['schema'] in {_CORE_SCHEMA, _GENERATIONAL}
                and item['request'] == asdict(request)
                and item['route'] == {**asdict(route), 'roles': sorted(route.roles)}
                and item['lease_id'] == 'ordinary-review-' + original, 'ordinary_core_review_record')
        runner = item['runner_request']
        require(type(runner) is dict and set(runner) ==
                {'lease_id', 'launch_sha256', 'slot', 'workspace_key', 'role_policy_sha256'}
                and runner['lease_id'] == item['lease_id']
                and runner['slot'] == digest({'schema': 'uif-role-slot/2', 'lease_id': item['lease_id']})
                and runner['workspace_key'] == 'ledger-' + digest({'original_id': original})
                and runner['role_policy_sha256'] == self.trust.role_policy_sha256
                and type(runner['launch_sha256']) is str and re.fullmatch(r'[a-f0-9]{64}', runner['launch_sha256']),
                'ordinary_core_review_record')
        return item

    @staticmethod
    def _core_lease(pool, lease_id, binding):
        matches = [row for row in pool.status() if row['id'] == lease_id]
        if not matches:
            return None
        require(len(matches) == 1 and matches[0]['binding'] == binding
                and matches[0]['fingerprint'] == digest(binding), 'ordinary_core_review_lease')
        return matches[0]

    @staticmethod
    def _generation_intent(original, request, route, binding, owner):
        lease = 'ordinary-review-' + original
        return {'schema': 'uif.core-review-owner-generation/1', 'original_id': original,
                'request_sha256': digest(asdict(request)), 'lease_id': lease,
                'binding_sha256': digest(binding),
                'route_sha256': digest({**asdict(route), 'roles': sorted(route.roles)}),
                'slot': digest({'schema': 'uif-role-slot/2', 'lease_id': lease}), 'owner': owner}

    @staticmethod
    def _slot_identity(fd):
        info = os.fstat(fd)
        return {'slot_dev': info.st_dev, 'slot_ino': info.st_ino}

    @staticmethod
    def _read_slot_record(fd, name):
        try:
            raw = _retained_handoff_bytes(fd, name, _LIMIT)
        except FileNotFoundError:
            return None
        value = decode(raw, limit=_LIMIT)
        require(raw == wire(value), 'ordinary_core_generation_record')
        return value

    @staticmethod
    def _retain_slot_record(fd, name, value):
        # The identity comes from this same private directory descriptor. Never
        # reopen a pathname to publish generation or retirement into another slot.
        raw = wire(value)
        require(0 < len(raw) <= _LIMIT, 'ordinary_core_generation_record')
        try:
            _publish_private_original(fd, name, raw, prefix='.owner-handoff-')
        except FileExistsError:
            pass  # Only identical previously committed bytes are reusable.
        require(_retained_handoff_bytes(fd, name, _LIMIT) == raw, 'ordinary_core_generation_record')
        os.fsync(fd)

    def _bound_generation(self, original, request, route, record):
        if record['schema'] == _CORE_SCHEMA:
            return None
        runner = record['runner_request']
        with _handoff_directory(self._core_slots / runner['slot']) as fd:
            generation = self._read_slot_record(fd, _GENERATION)
            require(generation is not None and digest(generation) == record['generation_sha256'],
                    'ordinary_core_generation_record')
            intent = self._generation_intent(original, request, route, record['binding'],
                                             validate_generation(generation.get('owner')))
            expected = {**intent, 'launch_sha256': runner['launch_sha256'], **self._slot_identity(fd)}
            require(self._core_read(original, '.core-generation-intent') == wire(intent)
                    and wire(generation) == wire(expected), 'ordinary_core_generation_record')
        return generation

    @staticmethod
    def _certificate(generation, issuer, death):
        validate_generation(issuer)
        previous = generation['owner']
        require(previous != issuer and previous['boot_id'] == issuer['boot_id']
                and previous['pid_namespace'] == issuer['pid_namespace']
                and death in ('pid-absent', 'pid-reused', 'process-exited'),
                'ordinary_core_retirement_identity')
        return {'schema': 'uif.core-review-owner-retirement/1', 'original_id': generation['original_id'],
                'request_sha256': generation['request_sha256'], 'slot': generation['slot'],
                'launch_sha256': generation['launch_sha256'], 'lease_id': generation['lease_id'],
                'generation_sha256': digest(generation), 'retired_by': issuer, 'death': death}

    def _retirement(self, generation):
        with _handoff_directory(self._core_slots / generation['slot']) as fd:
            identity = self._slot_identity(fd)
            require(all(generation.get(k) == v for k, v in identity.items()), 'ordinary_core_generation_record')
            receipt = self._read_slot_record(fd, _RETIREMENT)
        if receipt is not None:
            expected = self._certificate(generation, receipt.get('retired_by'), receipt.get('death'))
            require(receipt == expected, 'ordinary_core_retirement_record')
        return receipt

    def retire_core_review(self, request, *, route):
        """Certify death of the recorded owner; never acquire the helper's launch lock."""
        original = self._core_original(request, route)
        record = self._core_record(original, request, route)
        if record is None or record['schema'] != _GENERATIONAL or self._core_generation is None:
            return None
        current = self._core_generation.current()
        generation = self._bound_generation(original, request, route, record)
        self._verify_unmarked_core_slot(original, request, record)
        state = self._cold_core_lease(record)
        require(state is not None, 'ordinary_core_review_lease')
        if self._retirement(generation) is None:
            if current == generation['owner'] or state != 'running':
                return None
            issuer, reason = self._core_generation.certified_death(generation['owner'])
            require(issuer == current, 'ordinary_core_generation_custody')
            receipt = self._certificate(generation, issuer, reason)
            with _handoff_directory(self._core_slots / generation['slot']) as fd:
                identity = self._slot_identity(fd)
                require(all(generation.get(k) == v for k, v in identity.items()), 'ordinary_core_generation_record')
                self._retain_slot_record(fd, _RETIREMENT, receipt)
        return record['runner_request']

    def assert_core_review_current(self, call, reservation, request, *, route):
        """Verify the current Core disk intent after its live reservation check."""
        from stokowski import publication
        from ..stokowski_native_guarded_review import bind_current_guarded_review_assertion
        from ..stokowski_native_provider_runner import _protected_review_records

        self._core_original(request, route)
        bind_current_guarded_review_assertion(call, reservation, request)
        selected = {**asdict(route), 'roles': sorted(route.roles)}
        provider_intent = {'route_id': route.route_id, 'client': route.client, 'model': route.model,
                           'invocation': request.turn.invocation, 'role': 'review', 'selected_route': selected}
        # Before sending, Core replaced the posted author's settlement with its
        # review intent. The retained request seals the captured author bytes.
        checkpoint_raw, settlement_raw = _protected_review_records(publication, call.stage.workspace)
        live = decode(settlement_raw, limit=1024 * 1024)
        require(checkpoint_raw == reservation.checkpoint_json and
                (live.get('issue_id'), live.get('identifier'), live.get('state'), live.get('run'),
                 live.get('attempt') or 0, live.get('scope_sha256'), live.get('kind'), live.get('phase'))
                == (request.turn.issue_id, reservation.issue.identifier, request.turn.stage, request.turn.run,
                    request.turn.attempt, request.scope_sha256, 'worker', 'report-unknown')
                and live.get('guarded_review_request') == asdict(request)
                and live.get('provider_intent') == provider_intent and live.get('report_posted') is not True
                and not {'provider_receipt', 'provider_outcome', 'expected_report_body',
                         'guarded_review_report_started'}.intersection(live),
                'ordinary_core_review_live_intent')

    async def prepare_core_review(self, call, reservation, request, prompt, *, route):
        """Admit the actual Core reservation and retain its exact guarded slot."""
        from ..stokowski_native_guarded_review import bind_current_guarded_review_assertion
        from ..stokowski_native_git_publisher import validated_git_publication_binding
        from .ordinary_pool_review_launch import prepare_core_review_slot

        original = self._core_original(request, route)
        assert_current = bind_current_guarded_review_assertion(call, reservation, request)
        lifetime = self._core_lifetime
        generation_intent = None

        async def current():
            await assert_current(request)
            require(lifetime is self._core_lifetime, 'ordinary_core_review_owner_stopped')
            self.assert_core_review_current(call, reservation, request, route=route)
            if generation_intent is not None:
                require(self._core_generation.current() == generation_intent['owner'],
                        'ordinary_core_generation_custody')

        await current()
        checkpoint = validated_git_publication_binding(decode(reservation.checkpoint_json, limit=_LIMIT))
        workspace = call.stage.workspace
        issue_key = call.stage.issue_identifier.lower()
        require(re.fullmatch(r'uif-[1-9][0-9]*', issue_key)
                and re.fullmatch(r'stokowski/' + re.escape(issue_key) +
                                 r'/[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}', checkpoint.branch)
                and checkpoint.repo == route.repository and checkpoint.candidate == request.candidate
                and reservation.issue.id == request.turn.issue_id
                and reservation.issue.identifier == call.stage.issue_identifier
                and decode(reservation.authority_json, limit=_LIMIT).get('role') == 'review'
                and isinstance(workspace, Path) and workspace.is_dir()
                and workspace.resolve(strict=True) == workspace and workspace != Path('/')
                and type(prompt) is str and 0 < len(prompt.encode()) <= 65536
                and sha256(prompt.encode()).hexdigest() == request.prompt_sha256,
                'ordinary_core_review_candidate')
        lease = 'ordinary-review-' + original
        binding = {'branch': checkpoint.branch, 'head': checkpoint.candidate, 'owner': 'ordinary-reviewer',
                   'write_roots': [], 'resources': self.trust.resources, 'task_sha256': digest(asdict(request)),
                   'mode': 'native-review-read-only', 'read_roots': [str(workspace)],
                   'source_sha256': request.checkpoint_sha256}
        # flock fences other owner processes. A second task in this owner must
        # not reuse our fd while we await a quota or custody observation.
        require(original not in self._core_preparing, 'ordinary_core_review_preparing')
        # Read a predecessor's prospective pin BEFORE taking the operation
        # lock. That lock is itself positive start evidence to the typed helper.
        intent_raw = self._core_read(original, '.core-generation-intent')
        prior = self._core_record(original, request, route)
        if self._core_generation is not None:
            generation_intent = self._generation_intent(
                original, request, route, binding, self._core_generation.current())
            require((prior is None or prior['schema'] == _GENERATIONAL)
                    and (intent_raw is None or intent_raw == wire(generation_intent)),
                    'ordinary_core_generation_predecessor')
            slot = self._core_slots / generation_intent['slot']
            require(intent_raw is not None or (prior is None and not os.path.lexists(slot)),
                    'ordinary_core_generation_unwitnessed_slot')
            if os.path.lexists(slot):
                with _handoff_directory(slot) as fd:
                    require(self._read_slot_record(fd, _RETIREMENT) is None, 'ordinary_core_retirement_record')
            if prior is not None:
                self._bound_generation(original, request, route, prior)
            require(self._core_read(original, '.core-terminal') is None
                    and (prior is not None or self._core_read(original, '.core-admitted') is None),
                    'ordinary_core_review_terminal')
            # Preserve Core's originals before it replaces the settlement or
            # selects a fresh checkpoint. Never backfill a retained attempt.
            inputs = ((_AUTHOR_SETTLEMENT, reservation.author_settlement_json,
                       request.author_settlement_sha256, _AUTHOR_SETTLEMENT_LIMIT),
                      (_CHECKPOINT, reservation.checkpoint_json, request.checkpoint_sha256, _CHECKPOINT_LIMIT))
            for suffix, raw, pin, limit in inputs:
                require(type(raw) is bytes and 0 < len(raw) <= limit and sha256(raw).hexdigest() == pin,
                        'ordinary_core_retry_original')
                if intent_raw is not None or prior is not None:
                    require(self._core_read(original, suffix, limit=limit) == raw, 'ordinary_core_retry_original')
                else:
                    _retain_handoff_original(self.root, original + suffix, raw, limit)
            # Commit the generation before even taking the positive launch
            # flock. A later process can never claim an unwitnessed effect.
            _retain_handoff_original(self.root, original + '.core-generation-intent',
                                     wire(generation_intent), _LIMIT)
        else:
            require(intent_raw is None and (prior is None or prior['schema'] == _CORE_SCHEMA),
                    'ordinary_core_generation_custody')
        was_held = original in self._fences
        self._hold_fence(original)
        self._core_preparing.add(original)
        try:
            await current()
            record = self._core_record(original, request, route)
            marker = self._core_read(original, '.core-admitted')
            require(self._core_read(original, '.core-terminal') is None, 'ordinary_core_review_terminal')
            pool = self.pool_class(self.trust.pool_root, self.trust.capacity)
            row = self._core_lease(pool, lease, binding)
            require((row is None or record is not None and row['status'] == 'running')
                    and (record is None or record['binding'] == binding)
                    and (marker is None or row is not None and marker == wire(digest(record))),
                    'ordinary_core_review_admission')
            if row is None:
                provider = await self._core_provider()
                await current()
            if record is None:
                runner = prepare_core_review_slot(
                    request=request, prompt=prompt, workspace=workspace, lease_id=lease,
                    binding=binding, profile=self._core_profile,
                    timeout_seconds=self._core_timeout, root=self._core_slots)
                record = {'schema': _CORE_SCHEMA, 'request': asdict(request),
                          'route': {**asdict(route), 'roles': sorted(route.roles)}, 'lease_id': lease,
                          'binding': binding, 'runner_request': runner}
                if generation_intent is not None:
                    with _handoff_directory(self._core_slots / runner['slot']) as fd:
                        launch = _retained_handoff_bytes(fd, 'launch.json', _LIMIT)
                        require(sha256(launch).hexdigest() == runner['launch_sha256'], 'ordinary_core_review_slot_pin')
                        generation = {**generation_intent, 'launch_sha256': runner['launch_sha256'],
                                      **self._slot_identity(fd)}
                        self._retain_slot_record(fd, _GENERATION, generation)
                        record.update(schema=_GENERATIONAL, generation_sha256=digest(generation))
                _retain_handoff_original(self.root, original + '.core-review', wire(record), _LIMIT)
            # Pool's durable primary key is the original. Recover a matching
            # running lease without another admit; a terminal can only settle.
            await current()
            if generation_intent is not None:
                self._bound_generation(original, request, route, record)
            if row is None:
                try:
                    row = pool.admit(lease, binding, provider, self.trust.host(),
                                     core_checkpoint_json=reservation.checkpoint_json)
                except self.admission_errors as error:
                    raise Hold('ordinary_pool_review_pool_admission') from error
                require(row.get('id') == lease and row.get('status') == 'running'
                        and row.get('binding') == binding and row.get('fingerprint') == digest(binding),
                        'ordinary_core_review_admission')
            await current()
            _retain_handoff_original(self.root, original + '.core-admitted', wire(digest(record)), _LIMIT)
            self._core_calls[original] = (asyncio.current_task(), call, reservation)
            return record['runner_request']
        except BaseException:
            if not was_held:
                self._release_fence(original)
            raise
        finally:
            self._core_preparing.discard(original)

    def _verify_unmarked_core_slot(self, original, request, record):
        """Verify the immutable launch without consulting the mutable checkout."""
        runner, binding = record['runner_request'], record['binding']
        evaluation = digest(asdict(request))
        require(binding.get('owner') == 'ordinary-reviewer' and binding.get('mode') == 'native-review-read-only'
                and binding.get('write_roots') == [] and binding.get('head') == request.candidate
                and binding.get('task_sha256') == evaluation and binding.get('source_sha256') == request.checkpoint_sha256,
                'ordinary_core_review_slot_binding')
        intent = {'schema': 'uif.ordinary-review-guard-intent/1', 'original_id': original,
                  'evaluation_sha256': evaluation, 'binding': binding}
        admission = {'schema': 'uif.ordinary-review-admission/1', 'evaluation_sha256': evaluation,
                     'profile_sha256': request.reviewer_profile_sha256, 'role_policy_sha256': runner['role_policy_sha256'],
                     'lease_id': record['lease_id'], 'binding_sha256': digest(binding),
                     'source_sha256': request.checkpoint_sha256}
        key = {'original_id': original, 'issue_id': request.turn.issue_id,
               'intent_sha256': digest(intent), 'lease_id': record['lease_id']}
        fence = {'schema': 'uif-role-launch/1', 'request_sha256': runner['launch_sha256'],
                 'lease': record['lease_id'], 'binding_sha256': digest(binding)}
        with _handoff_directory(self._core_slots / runner['slot']) as slot:
            launch_raw = _retained_handoff_bytes(slot, 'launch.json', _LIMIT)
            launch = decode(launch_raw, limit=_LIMIT)
            work_raw = _retained_handoff_bytes(slot, 'request.json', _LIMIT)
            work = decode(work_raw, limit=_LIMIT)
            expected_review = {'profile_sha256': request.reviewer_profile_sha256, 'evaluation_sha256': evaluation,
                               'native_review': {'request_sha256': evaluation, 'candidate': request.candidate}}
            require(type(work.get('prompt')) is str and sha256(work['prompt'].encode()).hexdigest() == request.prompt_sha256
                    and work.get('ordinary_review') == expected_review, 'ordinary_core_review_slot_pin')
            require(launch_raw == wire(launch) and sha256(launch_raw).hexdigest() == runner['launch_sha256']
                    and launch.get('schema') == 'uif-role-launch/3' and launch.get('role') == 'review'
                    and launch.get('slot') == runner['slot'] and launch.get('key') == key
                    and launch.get('policy_sha256') == runner['role_policy_sha256']
                    and launch.get('admission_sha256') == digest(admission)
                    and launch.get('request_sha256') == sha256(work_raw).hexdigest(),
                    'ordinary_core_review_slot_pin')
            for name, expected in (('intent.json', intent), ('admission.json', admission), ('fence.json', fence)):
                require(_retained_handoff_bytes(slot, name, _LIMIT) == wire(expected),
                        'ordinary_core_review_slot_pin')

    def _cold_core_lease(self, record, *, with_outcome=False):
        # Use the typed broker's read-only Pool database view. Pool.status()
        # constructs a Pool, which may initialize or repair a missing schema.
        root = self.trust.pool_root
        try:
            with _handoff_directory(root) as root_fd:
                def identity():
                    meta = os.stat('state.sqlite', dir_fd=root_fd, follow_symlinks=False)
                    require(stat.S_ISREG(meta.st_mode) and meta.st_uid == self.trust.owner_uid
                            and meta.st_nlink == 1 and stat.S_IMODE(meta.st_mode) == 0o600,
                            'ordinary_core_review_pool_custody')
                    return meta.st_dev, meta.st_ino

                before = identity()
                with closing(sqlite3.connect((root / 'state.sqlite').as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
                    row = db.execute('SELECT binding, fingerprint, status, outcome FROM leases WHERE id=?',
                                     (record['lease_id'],)).fetchone()
                require(identity() == before, 'ordinary_core_review_pool_custody')
        except (FileNotFoundError, sqlite3.Error):
            raise Hold('ordinary_core_review_pool_unavailable') from None
        if row is None:
            return None
        binding, fingerprint, state, outcome = row
        require(type(binding) is str and decode(binding.encode(), limit=_LIMIT) == record['binding']
                and fingerprint == digest(record['binding'])
                and state in {'running', 'cancel_requested', 'uncertain', 'finished', 'failed'},
                'ordinary_core_review_lease')
        return (state, outcome) if with_outcome else state

    def lookup_core_review(self, request, *, route):
        """Observe the exact durable lease, including a lost admission acknowledgement."""
        original = self._core_original(request, route)
        record = self._core_record(original, request, route)
        marker = self._core_read(original, '.core-admitted')
        if record is None:
            require(marker is None, 'ordinary_core_review_record')
            return None
        require(marker is None or marker == wire(digest(record)), 'ordinary_core_review_record')
        self._bound_generation(original, request, route, record)
        if marker is None:
            if self._cold_core_lease(record) is None:
                require(self._core_read(original, '.core-terminal') is None, 'ordinary_core_review_lease')
                return None
            self._verify_unmarked_core_slot(original, request, record)
        else:
            pool = self.pool_class(self.trust.pool_root, self.trust.capacity)
            require(self._core_lease(pool, record['lease_id'], record['binding']) is not None,
                    'ordinary_core_review_lease')
        return record['runner_request']

    def close_core_review_fences(self):
        """Stop local launches while retaining every durable original for recovery."""
        self._core_lifetime = object()
        for original in self._core_calls.keys() | self._core_preparing:
            self._release_fence(original)

    def lookup_active_core_review(self, request, *, route):
        """Start only with the current Native process still fencing its admitted slot."""
        original = self._core_original(request, route)
        record = self._core_record(original, request, route)
        marker = self._core_read(original, '.core-admitted')
        if marker is None:
            return None
        require(original in self._fences and original not in self._core_preparing and record is not None
                and marker == wire(digest(record)) and self._core_read(original, '.core-terminal') is None,
                'ordinary_core_review_start_fence')
        generation = self._bound_generation(original, request, route, record)
        if generation is not None:
            require(self._core_generation is not None and self._core_generation.current() == generation['owner']
                    and self._retirement(generation) is None, 'ordinary_core_generation_custody')
        elif self._core_generation is not None:
            raise Hold('ordinary_core_generation_predecessor')
        active = self._core_calls.get(original)
        require(active is not None and not active[0].done(), 'ordinary_core_review_start_fence')
        _, call, reservation = active
        require(callable(call.owns_review_dispatch) and call.owns_review_dispatch() is True,
                'ordinary_core_review_start_custody')
        self.assert_core_review_current(call, reservation, request, route=route)
        pool = self.pool_class(self.trust.pool_root, self.trust.capacity)
        row = self._core_lease(pool, record['lease_id'], record['binding'])
        require(row is not None and row['status'] == 'running', 'ordinary_core_review_start_lease')
        return record['runner_request']

    def settle_core_review(self, request, terminal, *, route):
        """Consume the exact typed terminal from the authenticated guard observer."""
        original = self._core_original(request, route)
        require(original not in self._core_preparing, 'ordinary_core_review_preparing')
        record = self._core_record(original, request, route)
        require(record is not None, 'ordinary_core_review_settle')
        was_held = original in self._fences
        if record['schema'] == _GENERATIONAL:
            require(self._core_generation is not None, 'ordinary_core_generation_custody')
            self._core_generation.current()
            self._bound_generation(original, request, route, record)
        elif self._core_generation is None:
            self._hold_fence(original)
        # The authenticated terminal, its create-only journal, and Pool's
        # transaction serialize settlement; never establish a positive helper
        # start witness while observing a generational original.
        try:
            # A lost acknowledgement after Pool commit can precede the
            # admitted marker. An authenticated terminal can still finish
            # precisely that lease; it never grants permission to start it.
            marker = self._core_read(original, '.core-admitted')
            require(record is not None and (marker is None or marker == wire(digest(record))),
                    'ordinary_core_review_settle')
            if marker is None:
                self._verify_unmarked_core_slot(original, request, record)
                require(self._cold_core_lease(record) is not None, 'ordinary_core_review_lease')
            pool = self.pool_class(self.trust.pool_root, self.trust.capacity)
            require(self._core_lease(pool, record['lease_id'], record['binding']) is not None,
                    'ordinary_core_review_lease')
            outcome = self._terminal_outcome(terminal, record['runner_request']['launch_sha256'])
            _retain_handoff_original(self.root, original + '.core-terminal', wire(terminal), _LIMIT)
            pool.finish(record['lease_id'], True, outcome)
        except BaseException:
            if not was_held:
                self._release_fence(original)
            raise
        self._release_fence(original)

    def read_core_no_fork_terminal(self, request, *, route):
        """Return a guard-confirmed no-fork receipt only after the certified Pool release."""
        original = self._core_original(request, route)
        record = self._core_record(original, request, route)
        if record is None or record['schema'] != _GENERATIONAL or self._core_generation is None:
            return None
        self._core_generation.current()
        generation = self._bound_generation(original, request, route, record)
        certificate = self._retirement(generation)
        raw = self._core_read(original, '.core-terminal')
        if certificate is None or raw is None:
            return None
        self._verify_unmarked_core_slot(original, request, record)
        terminal = decode(raw, limit=_LIMIT)
        require(raw == wire(terminal), 'ordinary_core_retirement_terminal')
        outcome = self._terminal_outcome(terminal, generation['launch_sha256'])
        if terminal['state'] != 'refused-before-fork':
            return None
        expected = {'state': 'refused-before-fork', 'decision': 'cancel-before-start',
                    'request': generation['launch_sha256'], 'boot': certificate['retired_by']['boot_id'],
                    'isolation': 'uif-role-attempt-namespaces/1', 'cgroup': None, 'pid': None, 'exit_code': None}
        require(terminal['terminal'] == expected and outcome == 'failed', 'ordinary_core_retirement_terminal')
        if self._cold_core_lease(record, with_outcome=True) != ('failed', 'failed'):
            return None
        return terminal['receipt_sha256']

    def _read_core_retry_original(self, request, route, suffix, limit, pin):
        if self.read_core_no_fork_terminal(request, route=route) is None:
            return None
        raw = self._core_read(request.original(), suffix, limit=limit)
        if raw is not None:
            require(sha256(raw).hexdigest() == pin, 'ordinary_core_retry_original')
        return raw

    def read_core_retry_author(self, request, *, route):
        """Recover Core's exact posted author for a certified, settled no-fork review."""
        return self._read_core_retry_original(request, route, _AUTHOR_SETTLEMENT, _AUTHOR_SETTLEMENT_LIMIT,
                                              request.author_settlement_sha256)

    def read_core_retry_checkpoint(self, request, *, route):
        """Recover the exact original checkpoint for comparison to Core's next candidate."""
        return self._read_core_retry_original(request, route, _CHECKPOINT, _CHECKPOINT_LIMIT,
                                              request.checkpoint_sha256)
