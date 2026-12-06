"""Fixed UID-879 assembly over Native's Pool and the guarded review helper."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
from threading import Event

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import Hold, decode, digest, require, wire
from .ordinary_completion_recovery_transport import bind_native_completion_result_client
from .ordinary_foo_review_controller import ControllerReviewGuard, bind_controller_review_guard_listener
from .ordinary_foo_review_guard import TypedRoleHelper, observe_typed_review
from .ordinary_guarded_evaluator import PreparedGuardedEvaluation
from .ordinary_owner_transport import OwnerEndpoint
from .ordinary_pool_review_transport import bind_native_pool_review_client
from .ordinary_review_evidence import ProtectedOrdinaryResult
from .ordinary_review_journal import ReviewCustody
from .ordinary_review_worker import ReviewEvaluationRequest
from .ordinary_role_assembly import EnrolledAssembly
from .ordinary_role_launch import _load_site_inputs
from .ordinary_role_listener import open_enrolled_listener
from .remote_authority import protected_record

_CONFIG = Path('/etc/uif/ordinary-uif1348/review-controller.json')
_PREPARATION_SITE = _CONFIG.with_name('review-controller-preparation.py')
_PIN_ENV = 'UIF_FOO_REVIEW_CONTROLLER_CONFIG_SHA256'
_RECOVERY_ROOT = Path('/run/uif-1353-review-recovery')
_RECOVERY_CONFIG = Path('/etc/uif/ordinary-uif1348/recovery/review-controller.json')
_RECOVERY_PIN_ENV = 'UIF_FOO_HISTORICAL_REVIEW_CONTROLLER_CONFIG_SHA256'
_SCHEMA = 'uif.ordinary-foo-review-controller-host/1'
_POOL_SCHEMA = 'uif.ordinary-foo-review-controller-host/2'
_CONTROLLER_UID = 879
_REVIEWER_UID = 883
_NATIVE_UID = 1000
_SOCKET = Path('/run/uif-1348-7cf1f8ae/controller/review-guard.sock')
_NATIVE_SOCKET = Path('/run/uif-1348-7cf1f8ae/native/guard-source.sock')
_POOL_SOCKET = _NATIVE_SOCKET.with_name('review-pool.sock')
_HISTORICAL_PREFORK_ORIGINAL = 'e93ef59902e96f4fb7b5615599220d65c0fd6714ef72aa2c91bc25ef93e11ed0'
_HISTORICAL_PREFORK_SLOT = '0548670e2fb0df56d8de707d68526e8385c429f64073deb6e7e0c0691dd8ec22'
_HISTORICAL_PREFORK_LAUNCH = '2245a7e9604dac52fea150d43901547c65330e98d54be219aeb3abec0ff4b4a4'
_HELPER_SCHEMA = 'uif-role-launch/1'
_RETIREMENT_DECISION = 'cancel-before-start'
_RETIREMENT_ISOLATION = 'uif-role-attempt-namespaces/1'


def _path(value):
    require(type(value) is str and Path(value).is_absolute() and value != '/'
            and '..' not in Path(value).parts, 'ordinary_foo_review_controller_host_path')
    return Path(value)


def _endpoint(value):
    require(type(value) is dict and set(value) == {'path', 'uid'},
            'ordinary_foo_review_controller_host_endpoint')
    return OwnerEndpoint(_path(value['path']), value['uid'])


def _prepare_hold(original_id, stage):
    """Emit only an authenticated request identifier and fixed hold stage."""
    require(type(original_id) is str and len(original_id) == 64
            and all(value in '0123456789abcdef' for value in original_id)
            and stage in {'native-current', 'pool-prepare'},
            'ordinary_foo_review_controller_host_hold')
    print(f'Ordinary review held: original={original_id} stage={stage}.',
          file=sys.stderr, flush=True)


@dataclass(frozen=True)
class ControllerHostMaterial:
    release_sha256: str
    installation_sha256: str
    profile_sha256: str
    role_policy_sha256: str
    custody: ReviewCustody
    native_guard_source: OwnerEndpoint
    helper: TypedRoleHelper
    listener: OwnerEndpoint
    preparation_site_sha256: str | None = None
    pool_endpoint: OwnerEndpoint | None = None
    recovery: bool = False
    resume_reserved_prefork: bool = False

    def __post_init__(self):
        expected_listener = (_RECOVERY_ROOT / 'controller/review-guard.sock'
                             if self.recovery else _SOCKET)
        expected_native = (_RECOVERY_ROOT / 'native/guard-source.sock'
                           if self.recovery else _NATIVE_SOCKET)
        expected_pool = (_RECOVERY_ROOT / 'native/review-pool.sock'
                         if self.recovery else _POOL_SOCKET)
        require(type(self.recovery) is bool
                and type(self.resume_reserved_prefork) is bool
                and (not self.resume_reserved_prefork or not self.recovery and self.pool_endpoint is not None)
                and (self.custody.reviewer_uid, self.custody.native_uid) == (_REVIEWER_UID, _NATIVE_UID)
                and self.native_guard_source.uid == _NATIVE_UID and self.listener.uid == _CONTROLLER_UID
                and self.listener.path == expected_listener and self.native_guard_source.path == expected_native,
                'ordinary_foo_review_controller_host_material')
        for pin in (self.release_sha256, self.installation_sha256, self.profile_sha256,
                    self.role_policy_sha256):
            pinned_sha(pin)
        if self.preparation_site_sha256 is not None:
            pinned_sha(self.preparation_site_sha256)
        if self.pool_endpoint is not None:
            require(self.pool_endpoint == OwnerEndpoint(expected_pool, _NATIVE_UID)
                    and self.preparation_site_sha256 is None,
                    'ordinary_foo_review_controller_host_pool')


def _config(*, path=_CONFIG, pin_env=_PIN_ENV):
    pin = pinned_sha(os.environ.get(pin_env, ''))
    value = protected_record(path)
    require(type(value) is dict and value.get('schema') in (_SCHEMA, _POOL_SCHEMA)
            and digest(value) == pin,
            'ordinary_foo_review_controller_host_pin')
    return value


def _material(value, *, recovery=False):
    try:
        pool = value['schema'] == _POOL_SCHEMA
        adapter = 'native_pool_endpoint' if pool else 'preparation_site_sha256'
        required = {
            'schema', 'release_binding_sha256', 'installation_sha256', 'profile_sha256',
            'role_policy_sha256', 'custody', 'native_guard_source_endpoint', 'typed_helper',
            'listener_endpoint', adapter}
        require(required <= set(value) <= required | {'resume_reserved_prefork'},
            'ordinary_foo_review_controller_host_shape')
        custody = value['custody']
        require(type(custody) is dict and set(custody) == {
            'directory', 'reviewer', 'reviewer_uid', 'native_uid'},
            'ordinary_foo_review_controller_host_custody')
        helper = value['typed_helper']
        require(type(helper) is dict and set(helper) == {'path', 'sha256'},
                'ordinary_foo_review_controller_host_helper')
        return ControllerHostMaterial(
            pinned_sha(value['release_binding_sha256']), pinned_sha(value['installation_sha256']),
            pinned_sha(value['profile_sha256']), pinned_sha(value['role_policy_sha256']),
            ReviewCustody(_path(custody['directory']), AuthorityIdentity(**custody['reviewer']),
                          custody['reviewer_uid'], custody['native_uid']),
            _endpoint(value['native_guard_source_endpoint']),
            TypedRoleHelper(_path(helper['path']), pinned_sha(helper['sha256']), _CONTROLLER_UID),
            _endpoint(value['listener_endpoint']),
            None if pool else pinned_sha(value['preparation_site_sha256']),
            _endpoint(value['native_pool_endpoint']) if pool else None,
            recovery, value.get('resume_reserved_prefork', False))
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_foo_review_controller_host_shape') from None


@dataclass
class PreparedControllerReview:
    """One controller-owned immutable prepared record and its helper binding."""

    material: ControllerHostMaterial
    prepared_reader: object
    _prepared: dict = None
    _started: set = None
    prepared_lookup: object = None
    settle_pool: object = None
    hold_observer: object = _prepare_hold

    def __post_init__(self):
        require(callable(self.prepared_reader) and callable(self.hold_observer),
                'ordinary_foo_review_controller_host_prepared_reader')
        self._prepared = {} if self._prepared is None else self._prepared
        self._started = set() if self._started is None else self._started

    def _validate(self, request, current, candidate):
        require(type(request) is ReviewEvaluationRequest and type(current) is ProtectedOrdinaryResult
                and current.retained_signal == request.signal,
                'ordinary_foo_review_controller_host_prepared')
        require(type(candidate) is PreparedGuardedEvaluation and candidate.evaluation == request
                and candidate.reviewer_uid == self.material.custody.reviewer_uid
                and candidate.role_policy_sha256 == self.material.role_policy_sha256
                and type(candidate.runner_request) is dict
                and digest(candidate.runner_request) == pinned_sha(candidate.runner_request_sha256),
                'ordinary_foo_review_controller_host_prepared')
        for key in ('slot', 'launch_sha256', 'lease_id', 'role_policy_sha256'):
            require(key in candidate.runner_request and type(candidate.runner_request[key]) is str
                    and bool(candidate.runner_request[key]), 'ordinary_foo_review_controller_host_prepared')
        require(candidate.runner_request['role_policy_sha256'] == candidate.role_policy_sha256,
                'ordinary_foo_review_controller_host_prepared')
        prior = self._prepared.setdefault(request.original_id, candidate)
        require(prior == candidate, 'ordinary_foo_review_controller_host_prepared_drift')
        return prior

    def prepare(self, request, current):
        try:
            candidate = self.prepared_reader(request, current)
            return self._validate(request, current, candidate)
        except (OSError, Hold):
            # Do not render exception text or a path: this controller has the
            # already-authenticated request original and a fixed stage only.
            self.hold_observer(request.original_id, 'pool-prepare')
            raise

    def _existing(self, request, current):
        if self.prepared_lookup is None:
            return self.prepare(request, current)
        candidate = self._prepared.get(request.original_id)
        if candidate is None:
            candidate = self.prepared_lookup(request)
        return None if candidate is None else self._validate(request, current, candidate)

    def start(self, request, current):
        prepared = self._existing(request, current)
        require(prepared is not None, 'ordinary_foo_review_controller_host_original')
        key = prepared.runner_request_sha256
        if key in self._started:
            # A lost reply is reconciled by observation, never a second start.
            self.observe(request, current)
            return None
        self._started.add(key)
        try:
            reply = self.material.helper.call('start', prepared.runner_request['slot'])
        except (OSError, Hold, subprocess.SubprocessError):
            self.observe(request, current)
            raise Hold('ordinary_foo_review_controller_host_start_uncertain') from None
        require(reply.get('request_sha256') == prepared.runner_request['launch_sha256']
                and reply.get('state') in {'running', 'exited-clean'},
                'ordinary_foo_review_controller_host_start')

    def observe(self, request, current):
        prepared = self._existing(request, current)
        if prepared is None:
            return None
        runner = prepared.runner_request
        reply = self.material.helper.call('observe', runner['slot'])
        if self.settle_pool is not None and 'terminal' in reply:
            self.settle_pool(request, {field: reply[field] for field in (
                'state', 'request_sha256', 'receipt_sha256', 'exit_code', 'terminal')})
        return observe_typed_review(self.material.helper, evaluation=request, slot=runner['slot'],
                                    launch_sha256=runner['launch_sha256'], lease_id=runner['lease_id'],
                                    role_policy_sha256=runner['role_policy_sha256'], reply=reply)

    def observe_prefork(self, request, current):
        """Read the exact protected launch without creating a Pool reservation."""
        if self.material.resume_reserved_prefork:
            runner = self._retained_runner(request, current)
            return runner is not None and self._observe_absent(runner['slot'], runner['launch_sha256'])

        require(self.material.recovery is True
                and request.original_id == _HISTORICAL_PREFORK_ORIGINAL,
                'ordinary_foo_review_controller_host_prefork_scope')
        # The retained e93 attempt was refused before a Pool preparation row
        # was durably published.  Do not turn an absence observation into a
        # fresh prepare.  A row that does exist is a read-only consistency
        # check, not a prerequisite for this exact historical observation.
        prepared = self._prepared.get(request.original_id)
        if prepared is None and self.prepared_lookup is not None:
            prepared = self.prepared_lookup(request)
        if prepared is not None:
            prepared = self._validate(request, current, prepared)
            require(prepared.runner_request['slot'] == _HISTORICAL_PREFORK_SLOT
                    and prepared.runner_request['launch_sha256'] == _HISTORICAL_PREFORK_LAUNCH,
                    'ordinary_foo_review_controller_host_prefork_binding')
        return self._observe_absent(_HISTORICAL_PREFORK_SLOT, _HISTORICAL_PREFORK_LAUNCH)

    def _retained_runner(self, request, current):
        require(self.material.resume_reserved_prefork and self.prepared_lookup is not None,
                'ordinary_foo_review_controller_host_prefork_scope')
        prepared = self.prepared_lookup(request)
        if prepared is None:
            return None
        runner = self._validate(request, current, prepared).runner_request
        require(runner['slot'] == digest({'schema': 'uif-role-slot/2', 'lease_id': runner['lease_id']}),
                'ordinary_foo_review_controller_host_prefork_binding')
        return runner

    def _observe_absent(self, slot, launch_sha256):
        reply = self.material.helper.call('observe', slot)
        # ``LaunchObservation`` is serialized with every field.  Require the
        # whole canonical absent shape, rather than treating a clean exit,
        # receipt, terminal record, or any other state as absence.
        canonical = {
            'schema': _HELPER_SCHEMA,
            'state': 'absent',
            'request_sha256': launch_sha256,
            'receipt_sha256': None,
            'exit_code': None,
            'output_sha256': None,
        }
        if reply == canonical:
            return True
        require(type(reply) is dict and reply.get('request_sha256') == launch_sha256
                and reply.get('schema') == _HELPER_SCHEMA
                and reply.get('state') in {'prepared', 'running', 'exited-clean',
                                           'refused-before-fork', 'uncertain'},
                'ordinary_foo_review_controller_host_prefork_observation')
        return False

    def resume_prefork(self, request, current):
        runner = self._retained_runner(request, current)
        require(runner is not None and self._observe_absent(runner['slot'], runner['launch_sha256']),
                'ordinary_foo_review_controller_host_prefork_not_absent')
        # The helper writes its create-only reservation before forking. If an
        # enrolled start won the slot after the read, the helper only observes
        # that already reserved original.
        reply = self.material.helper.call('start', runner['slot'])
        require(reply.get('request_sha256') == runner['launch_sha256']
                and reply.get('state') in {'running', 'exited-clean'},
                'ordinary_foo_review_controller_host_start')


def build_controller_host(*, assembly, prepared_reader=None, material=None):
    """Connect the root-pinned controller to the active Pool owner."""
    require(type(assembly) is EnrolledAssembly and assembly.role == 'review-controller'
            and assembly.uid == _CONTROLLER_UID, 'ordinary_foo_review_controller_host_assembly')
    material = _material(_config()) if material is None else material
    require(type(material) is ControllerHostMaterial
            and assembly.release_sha256 == material.release_sha256
            and assembly.installation_sha256 == material.installation_sha256
            and os.getuid() == os.geteuid() == _CONTROLLER_UID,
            'ordinary_foo_review_controller_host_assembly')
    native_read = bind_native_completion_result_client(endpoint=material.native_guard_source,
        owner_uid=_CONTROLLER_UID, release_sha256=material.release_sha256)

    def read_current(signal):
        try:
            current = native_read(signal)
            require(type(current) is ProtectedOrdinaryResult and current.retained_signal == signal,
                    'ordinary_foo_review_controller_host_native')
        except (OSError, Hold):
            _prepare_hold(digest({'schema': 'uif.ordinary-review-run/1',
                                  'signal': asdict(signal)}), 'native-current')
            raise
        return current

    if material.pool_endpoint is None:
        prepared = PreparedControllerReview(material, prepared_reader)
    else:
        require(prepared_reader is None, 'ordinary_foo_review_controller_host_pool')
        prepare, lookup, settle = bind_native_pool_review_client(
            endpoint=material.pool_endpoint, controller_uid=_CONTROLLER_UID, native_uid=_NATIVE_UID,
            release_sha256=material.release_sha256, profile_sha256=material.profile_sha256)
        prepared = PreparedControllerReview(material, lambda request, _current: prepare(request),
                                            prepared_lookup=lookup, settle_pool=settle)
    guard = ControllerReviewGuard(_CONTROLLER_UID, _REVIEWER_UID, material.custody,
        read_current, prepared.prepare, prepared.start, prepared.observe,
        prepared.observe_prefork if material.recovery or material.resume_reserved_prefork else None,
        prepared.resume_prefork if material.resume_reserved_prefork else None)
    listener = bind_controller_review_guard_listener(guard=guard,
        release_sha256=material.release_sha256, profile_sha256=material.profile_sha256)
    return material, guard, listener


def _serve_guard_listener(endpoint, ingress):
    stop = Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    with open_enrolled_listener(endpoint=endpoint, group_id=_CONTROLLER_UID,
                                approved_peer_uid=_REVIEWER_UID) as listener:
        listener.settimeout(1)
        while not stop.is_set():
            try:
                connection, _ = listener.accept()
            except TimeoutError:
                continue
            try:
                ingress(connection)
            except (OSError, Hold, subprocess.SubprocessError):
                print('Ordinary review request held.', file=sys.stderr, flush=True)


def _serve_controller(*, config_path, config_pin_env, recovery):
    """Mount the protected preparation producer under the installed Controller UID."""
    stage = 'invocation'
    try:
        require(not sys.argv[1:] and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
                and os.getresuid() == os.getresgid() == (_CONTROLLER_UID,) * 3,
                'ordinary_foo_review_controller_host_invocation')
        stage = 'protected configuration'
        material = _material(_config(path=config_path, pin_env=config_pin_env), recovery=recovery)
        prepared_reader = None
        if material.pool_endpoint is None:
            stage = 'protected preparation producer'
            site = _load_site_inputs(_PREPARATION_SITE, material.preparation_site_sha256)
            prepared_reader = site(material=material)
        assembly = EnrolledAssembly('review-controller', _CONTROLLER_UID, _CONTROLLER_UID,
            material.release_sha256, material.installation_sha256, (('review-guard', material.listener),))
        _, _, ingress = build_controller_host(assembly=assembly, prepared_reader=prepared_reader, material=material)
        stage = 'enrolled listener'
        _serve_guard_listener(material.listener, ingress)
    except (OSError, Hold, SyntaxError, TypeError, ValueError):
        print(f'Ordinary review controller startup held at {stage}.', file=sys.stderr, flush=True)
        raise SystemExit(78) from None


def main():
    """Mount the ordinary protected preparation producer."""
    _serve_controller(config_path=_CONFIG, config_pin_env=_PIN_ENV, recovery=False)


def run_historical_recovery_controller():
    """Mount only the isolated controller for the sealed recovery packet."""
    _serve_controller(config_path=_RECOVERY_CONFIG, config_pin_env=_RECOVERY_PIN_ENV,
                      recovery=True)


@dataclass(frozen=True)
class ReviewRetirementHelper:
    """The separately enrolled one-action helper for atomic no-start retirement."""

    path: Path
    sha256: str

    def __post_init__(self):
        require(isinstance(self.path, Path) and _path(str(self.path)) == self.path,
                'current_controller_review_retirement_helper')
        pinned_sha(self.sha256)

    def retire(self, slot):
        require(os.getuid() == os.geteuid() == _CONTROLLER_UID,
                'current_controller_review_role')
        pinned_sha(slot)
        info = self.path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                and not info.st_mode & 0o022 and sha256(self.path.read_bytes()).hexdigest() == self.sha256,
                'current_controller_review_retirement_helper')
        complete = subprocess.run(
            ['/usr/bin/sudo', '-n', '--', str(self.path), 'retire', slot],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            close_fds=True, timeout=12, check=True, env={'PATH':'/usr/bin:/bin', 'LANG':'C.UTF-8'},
        )
        reply = decode(complete.stdout, limit=16_384)
        require(type(reply) is dict and complete.stdout == wire(reply) + b'\n',
                'current_controller_review_retirement_reply')
        return reply


@dataclass(frozen=True)
class CurrentControllerReview:
    """Fixed UID879 operations on reservations admitted by the current Native owner."""

    helper: TypedRoleHelper
    profile_sha256: str
    role_policy_sha256: str
    lookup_pool: object
    settle_pool: object
    lookup_active_pool: object
    retirement_helper: ReviewRetirementHelper | None = None
    lookup_retirement_pool: object = None

    def __post_init__(self):
        pinned_sha(self.profile_sha256)
        pinned_sha(self.role_policy_sha256)
        require(type(self.helper) is TypedRoleHelper and self.helper.controller_uid == _CONTROLLER_UID
                and all(callable(item) for item in (self.lookup_pool, self.lookup_active_pool, self.settle_pool)),
                'current_controller_review_binding')
        if self.retirement_helper is not None or self.lookup_retirement_pool is not None:
            require(type(self.retirement_helper) is ReviewRetirementHelper
                    and self.retirement_helper.path != self.helper.path
                    and self.retirement_helper.sha256 != self.helper.sha256
                    and callable(self.lookup_retirement_pool), 'current_controller_review_retirement_binding')

    def _runner(self, request, *, lookup=None):
        from ..stokowski_native_guarded_review import GuardedNativeReviewRequest
        from .ordinary_pool_review_transport import _core_runner

        require(os.getuid() == os.geteuid() == _CONTROLLER_UID and type(request) is GuardedNativeReviewRequest
                and request.reviewer_profile_sha256 == self.profile_sha256, 'current_controller_review_role')
        runner = (self.lookup_pool if lookup is None else lookup)(request)
        if runner is None:
            return None
        require(_core_runner(runner, request)['role_policy_sha256'] == self.role_policy_sha256,
                'current_controller_review_policy')
        return runner

    def lookup(self, request):
        return self._runner(request) is not None

    def _prefork_observation(self, runner):
        """Only the exact helper absence proves no reservation has won this slot."""
        return self._slot_state(runner, self.helper.call('observe', runner['slot']))

    @staticmethod
    def _slot_state(runner, reply):
        launch = runner['launch_sha256']
        require(type(reply) is dict and reply.get('request_sha256') == launch
                and reply.get('schema') == _HELPER_SCHEMA, 'current_controller_review_original')
        state = reply.get('state')
        if state == 'absent':
            require(reply == {'schema': _HELPER_SCHEMA, 'request_sha256': launch, 'state': 'absent',
                              'receipt_sha256': None, 'output_sha256': None, 'exit_code': None},
                    'current_controller_review_start_uncertain')
        else:
            require(state in ('prepared', 'running', 'exited-clean', 'refused-before-fork', 'uncertain'),
                    'current_controller_review_start_uncertain')
        return state

    def prefork_absent(self, request):
        """Read the retained slot only. Absence confers no authority to start."""
        runner = self._runner(request)
        return runner is not None and self._prefork_observation(runner) == 'absent'

    def start(self, request):
        runner = self._runner(request, lookup=self.lookup_active_pool)
        require(runner is not None, 'current_controller_review_inactive')
        slot, launch = runner['slot'], runner['launch_sha256']
        state = self._prefork_observation(runner)
        if state in ('running', 'exited-clean'):
            return
        require(state == 'absent', 'current_controller_review_start_uncertain')
        # The broker atomically creates its original before fork, rechecks
        # the Native lock and Pool row, and only observes a competing start.
        reply = self.helper.call('start', slot)
        require(reply.get('request_sha256') == launch and reply.get('schema') == _HELPER_SCHEMA
                and reply.get('state') in ('running', 'exited-clean'), 'current_controller_review_start_uncertain')

    def retire_prefork(self, request):
        """Settle only an observed no-fork terminal for the certified dead original."""
        from .ordinary_pool_review_transport import _terminal

        require(self.retirement_helper is not None and self.lookup_retirement_pool is not None,
                'current_controller_review_retirement_not_enrolled')
        runner = self._runner(request, lookup=self.lookup_retirement_pool)
        if runner is None:
            return False
        slot = runner['slot']
        reply = self.helper.call('observe', slot)
        if self._slot_state(runner, reply) == 'absent':
            try:
                reply = self.retirement_helper.retire(slot)
            except (OSError, Hold, subprocess.SubprocessError):
                # An uncertain no-start submission is reconciled by reading
                # the same helper witness. Never retry the invocation here.
                reply = self.helper.call('observe', slot)
        if self._slot_state(runner, reply) != 'refused-before-fork':
            return False
        fields = {'state', 'request_sha256', 'receipt_sha256', 'exit_code', 'terminal'}
        require(fields <= reply.keys(), 'current_controller_review_retirement_terminal')
        terminal = _terminal({key: reply[key] for key in fields})
        recorded = terminal['terminal']
        require(set(recorded) == {'state', 'decision', 'request', 'boot', 'isolation', 'cgroup', 'pid', 'exit_code'}
                and recorded['decision'] == _RETIREMENT_DECISION
                and recorded['isolation'] == _RETIREMENT_ISOLATION
                and type(recorded['boot']) is str and bool(recorded['boot'])
                and (recorded['pid'], recorded['cgroup']) == (None, None),
                'current_controller_review_retirement_terminal')
        self.settle_pool(request, terminal)
        return True

    def observe(self, request):
        from .ordinary_foo_review_guard import observe_current_typed_native_review
        from .ordinary_pool_review_transport import _terminal

        runner = self._runner(request)
        if runner is None:
            return None
        reply = self.helper.call('observe', runner['slot'])
        result = observe_current_typed_native_review(
            self.helper, native_request=request, slot=runner['slot'], lease_id=runner['lease_id'],
            role_policy_sha256=runner['role_policy_sha256'], launch_sha256=runner['launch_sha256'], reply=reply,
        )
        if reply['state'] in ('exited-clean', 'refused-before-fork'):
            fields = {'state', 'request_sha256', 'receipt_sha256', 'exit_code', 'terminal'}
            require(fields <= reply.keys(), 'current_controller_review_terminal')
            terminal = _terminal({key: reply[key] for key in fields})
            self.settle_pool(request, terminal)
        return result


def bind_current_controller_host(*, helper, pool_endpoint, release_sha256, profile_sha256, role_policy_sha256,
                                 retirement_helper=None):
    """Assemble the current guard from owner-supplied protected site bindings."""
    from .ordinary_pool_review_transport import bind_current_native_pool_review_client
    from .ordinary_review_guard_transport import bind_current_controller_review_guard_ingress

    require(type(pool_endpoint) is OwnerEndpoint and pool_endpoint.uid == _NATIVE_UID
            and pool_endpoint.path not in (_POOL_SOCKET, _RECOVERY_ROOT / 'native/review-pool.sock'),
            'current_controller_review_pool_endpoint')
    retiring = retirement_helper is not None
    lookup, settle, active, *retirement = bind_current_native_pool_review_client(
        endpoint=pool_endpoint, controller_uid=_CONTROLLER_UID, native_uid=_NATIVE_UID,
        release_sha256=release_sha256, profile_sha256=profile_sha256, include_active=True,
        include_retirement=retiring,
    )
    guard = CurrentControllerReview(helper, profile_sha256, role_policy_sha256, lookup, settle, active,
                                    retirement_helper, retirement[0] if retiring else None)
    return bind_current_controller_review_guard_ingress(
        release_sha256=release_sha256, profile_sha256=profile_sha256,
        lookup=guard.lookup, start=guard.start, observe=guard.observe, prefork_absent=guard.prefork_absent,
        retire_prefork=guard.retire_prefork if retiring else None,
    )


_CURRENT_CONFIG = Path('/etc/uif-stokowski/current-review-controller.json')
_CURRENT_PIN_ENV = 'UIF_CURRENT_REVIEW_CONTROLLER_CONFIG_SHA256'


def _current_controller_site(config, pin):
    """Resolve only the independently pinned current-role installer inputs."""
    fields = {'schema', 'release_sha256', 'profile_sha256', 'role_policy_sha256',
              'listener_endpoint', 'native_pool_endpoint', 'typed_helper'}
    require(type(config) is dict and digest(config) == pinned_sha(pin), 'current_controller_review_site')
    schema = config.get('schema')
    retiring = schema == 'uif.current-review-controller-host/2'
    require(schema in ('uif.current-review-controller-host/1', 'uif.current-review-controller-host/2')
            and set(config) == (fields | {'retirement_helper'} if retiring else fields),
            'current_controller_review_site')
    listener = _endpoint(config['listener_endpoint'])
    pool = _endpoint(config['native_pool_endpoint'])
    helper = config['typed_helper']
    require(listener.uid == _CONTROLLER_UID and listener.path != pool.path
            and listener.path.is_relative_to('/run') and pool.path.is_relative_to('/run')
            and all(not path.is_relative_to(root) for path in (listener.path, pool.path)
                    for root in (_RECOVERY_ROOT, _SOCKET.parents[1]))
            and type(helper) is dict and set(helper) == {'path', 'sha256'},
            'current_controller_review_site')
    retirement = None
    if retiring:
        candidate = config['retirement_helper']
        require(type(candidate) is dict and set(candidate) == {'path', 'sha256'},
                'current_controller_review_site')
        retirement = ReviewRetirementHelper(_path(candidate['path']), pinned_sha(candidate['sha256']))
    ingress = bind_current_controller_host(
        helper=TypedRoleHelper(_path(helper['path']), pinned_sha(helper['sha256']), _CONTROLLER_UID),
        pool_endpoint=pool, release_sha256=pinned_sha(config['release_sha256']),
        profile_sha256=pinned_sha(config['profile_sha256']), role_policy_sha256=pinned_sha(config['role_policy_sha256']),
        retirement_helper=retirement,
    )
    return listener, ingress


def run_current_review_controller():
    """Root-pinned current host entry, running solely as the enrolled guard."""
    require(not sys.argv[1:] and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and os.getresuid() == os.getresgid() == (_CONTROLLER_UID,) * 3, 'current_controller_review_role')
    config = protected_record(_CURRENT_CONFIG)
    listener, ingress = _current_controller_site(config, os.environ.get(_CURRENT_PIN_ENV, ''))
    _serve_guard_listener(listener, ingress)
