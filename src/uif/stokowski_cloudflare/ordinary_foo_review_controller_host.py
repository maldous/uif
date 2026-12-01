"""Fixed UID-879 assembly for the independent guarded reviewer controller.

This host owns neither an approval nor a reviewer decision.  It reads the
exact Native result over Native's guard-source endpoint, then hands an already
prepared immutable controller/Pool reservation to the installed typed helper.
The legacy producer remains the sole creator of that reservation.
"""

from dataclasses import dataclass
import os
from pathlib import Path
import signal
import subprocess
import sys
from threading import Event

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import Hold, digest, require
from .ordinary_completion_recovery_transport import bind_native_completion_result_client
from .ordinary_foo_review_controller import ControllerReviewGuard, bind_controller_review_guard_listener
from .ordinary_foo_review_guard import TypedRoleHelper, observe_typed_review
from .ordinary_guarded_evaluator import PreparedGuardedEvaluation
from .ordinary_owner_transport import OwnerEndpoint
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
_SCHEMA = 'uif.ordinary-foo-review-controller-host/1'
_CONTROLLER_UID = 879
_REVIEWER_UID = 883
_NATIVE_UID = 1000
_SOCKET = Path('/run/uif-1348-7cf1f8ae/controller/review-guard.sock')
_NATIVE_SOCKET = Path('/run/uif-1348-7cf1f8ae/native/guard-source.sock')


def _path(value):
    require(type(value) is str and Path(value).is_absolute() and value != '/'
            and '..' not in Path(value).parts, 'ordinary_foo_review_controller_host_path')
    return Path(value)


def _endpoint(value):
    require(type(value) is dict and set(value) == {'path', 'uid'},
            'ordinary_foo_review_controller_host_endpoint')
    return OwnerEndpoint(_path(value['path']), value['uid'])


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

    def __post_init__(self):
        require((self.custody.reviewer_uid, self.custody.native_uid) == (_REVIEWER_UID, _NATIVE_UID)
                and self.native_guard_source.uid == _NATIVE_UID and self.listener.uid == _CONTROLLER_UID
                and self.listener.path == _SOCKET and self.native_guard_source.path == _NATIVE_SOCKET,
                'ordinary_foo_review_controller_host_material')
        for pin in (self.release_sha256, self.installation_sha256, self.profile_sha256,
                    self.role_policy_sha256):
            pinned_sha(pin)
        if self.preparation_site_sha256 is not None:
            pinned_sha(self.preparation_site_sha256)


def _config():
    pin = pinned_sha(os.environ.get(_PIN_ENV, ''))
    value = protected_record(_CONFIG)
    require(type(value) is dict and value.get('schema') == _SCHEMA and digest(value) == pin,
            'ordinary_foo_review_controller_host_pin')
    return value


def _material(value):
    try:
        require(set(value) == {
            'schema', 'release_binding_sha256', 'installation_sha256', 'profile_sha256',
            'role_policy_sha256', 'custody', 'native_guard_source_endpoint', 'typed_helper',
            'listener_endpoint', 'preparation_site_sha256'},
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
            _endpoint(value['listener_endpoint']), pinned_sha(value['preparation_site_sha256']))
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_foo_review_controller_host_shape') from None


@dataclass
class PreparedControllerReview:
    """One controller-owned immutable prepared record and its helper binding."""

    material: ControllerHostMaterial
    prepared_reader: object
    _prepared: dict = None
    _started: set = None

    def __post_init__(self):
        require(callable(self.prepared_reader), 'ordinary_foo_review_controller_host_prepared_reader')
        self._prepared = {} if self._prepared is None else self._prepared
        self._started = set() if self._started is None else self._started

    def prepare(self, request, current):
        require(type(request) is ReviewEvaluationRequest and type(current) is ProtectedOrdinaryResult
                and current.retained_signal == request.signal,
                'ordinary_foo_review_controller_host_prepared')
        candidate = self.prepared_reader(request, current)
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

    def _existing(self, request, current):
        value = self.prepare(request, current)
        require(value.evaluation.original_id == request.original_id,
                'ordinary_foo_review_controller_host_original')
        return value

    def start(self, request, current):
        prepared = self._existing(request, current)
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
        runner = prepared.runner_request
        return observe_typed_review(self.material.helper, evaluation=request, slot=runner['slot'],
                                    launch_sha256=runner['launch_sha256'], lease_id=runner['lease_id'],
                                    role_policy_sha256=runner['role_policy_sha256'])


def build_controller_host(*, assembly, prepared_reader, material=None):
    """Build Controller-only hooks from a protected legacy prepared-record reader.

    ``prepared_reader`` is deliberately required: the checked live broker's
    original native-review launcher is the only producer of an immutable Pool
    lease/projection. This module never reconstructs one from Native data.
    """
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
        current = native_read(signal)
        require(type(current) is ProtectedOrdinaryResult and current.retained_signal == signal,
                'ordinary_foo_review_controller_host_native')
        return current

    prepared = PreparedControllerReview(material, prepared_reader)
    guard = ControllerReviewGuard(_CONTROLLER_UID, _REVIEWER_UID, material.custody,
        read_current, prepared.prepare, prepared.start, prepared.observe)
    listener = bind_controller_review_guard_listener(guard=guard,
        release_sha256=material.release_sha256, profile_sha256=material.profile_sha256)
    return material, guard, listener


def main():
    """Mount the protected preparation producer under the installed Controller UID."""
    stage = 'invocation'
    try:
        require(not sys.argv[1:] and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
                and os.getresuid() == os.getresgid() == (_CONTROLLER_UID,) * 3,
                'ordinary_foo_review_controller_host_invocation')
        stage = 'protected configuration'
        material = _material(_config())
        stage = 'protected preparation producer'
        site = _load_site_inputs(_PREPARATION_SITE, material.preparation_site_sha256)
        prepared_reader = site(material=material)
        assembly = EnrolledAssembly('review-controller', _CONTROLLER_UID, _CONTROLLER_UID,
            material.release_sha256, material.installation_sha256, (('review-guard', material.listener),))
        _, _, ingress = build_controller_host(assembly=assembly, prepared_reader=prepared_reader, material=material)
        stop = Event()
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: stop.set())
        stage = 'enrolled listener'
        with open_enrolled_listener(endpoint=material.listener, group_id=_CONTROLLER_UID,
                                    approved_peer_uid=_REVIEWER_UID) as listener:
            listener.settimeout(1)
            while not stop.is_set():
                try:
                    connection, _ = listener.accept()
                except TimeoutError:
                    continue
                try:
                    ingress(connection)
                except (OSError, Hold):
                    print('Ordinary review request held.', file=sys.stderr, flush=True)
    except (OSError, Hold, SyntaxError, TypeError, ValueError):
        print(f'Ordinary review controller startup held at {stage}.', file=sys.stderr, flush=True)
        raise SystemExit(78) from None
