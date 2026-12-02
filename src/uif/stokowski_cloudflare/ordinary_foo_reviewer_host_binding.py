"""Pinned Foo host adapter for the enrolled, no-write reviewer.

The role configuration names no executable callbacks.  Its only credential
field is the installed review credential *reference*; this module validates
the reference's custody but never opens it.  The protected review service
constructs ``ReviewerGuardBroker`` from its already authenticated guard and
passes it at startup.  This keeps the current guarded reservation/projection
in the trusted producer rather than rebuilding it from stdout or a historical
review record.
"""

import asyncio
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import Hold, digest, require, wire
from .native_composition import _retain_handoff_original
from .ordinary_foo_reviewer_site import FooReviewerMaterial, FooReviewerSources
from .ordinary_completion_recovery_transport import bind_native_completion_result_client
from .ordinary_evaluator_finalizer import GuardedNoWriteLaunch
from .ordinary_evaluator_receipts import GuardedEvaluatorReservation
from .ordinary_guarded_evaluator import PreparedGuardedEvaluation
from .ordinary_owner_transport import OwnerEndpoint
from .ordinary_review_guard_transport import bind_controller_review_guard_client
from .ordinary_review_journal import ReviewCustody
from .ordinary_review_worker import (
    FirstGuardedBootstrapEligibility, FirstGuardedRecoveryBinding,
    FirstGuardedRecoveryEvidence, ReviewEvaluationRequest,
)
from .ordinary_reviewer_decision import ReviewerAuthoredDecision, read_guarded_review_decision
from .ordinary_role_assembly import EnrolledAssembly
from .remote_authority import protected_record
from .stock_codex import StockCodexBinding, StockCodexRoute


_CONFIG = Path('/etc/uif/ordinary-uif1348/reviewer.json')
_PIN_ENV = 'UIF_FOO_REVIEWER_CONFIG_SHA256'
_RECOVERY_ROOT = Path('/run/uif-1353-review-recovery')
_RECOVERY_CONFIG = Path('/etc/uif/ordinary-uif1348/recovery/reviewer.json')
_RECOVERY_PIN_ENV = 'UIF_FOO_HISTORICAL_REVIEWER_CONFIG_SHA256'
_SCHEMA = 'uif.ordinary-foo-reviewer-host/1'
_REVIEW_ROOT = Path('/var/lib/uif-role-attempts/review')
_HISTORICAL_ROOT = Path('/var/lib/uif-stokowski/ordinary-uif1348/historical-review-bootstrap-20261202')
_HISTORICAL_PACKET = _HISTORICAL_ROOT / 'first-guarded-unstarted.json'
_HISTORICAL_SCHEMA = 'uif.bootstrap-historical-review-unstarted/1'
_HISTORICAL_REVIEW = 'e93ef59902e96f4fb7b5615599220d65c0fd6714ef72aa2c91bc25ef93e11ed0'
_HISTORICAL_RELEASE = '7d74d30a16829dfa21182fea37fa53274bfa1c48121028d5bb743d8fff980674'
_HISTORICAL_PROFILE = 'f9a1c855d6d93e2689784a7e97e1e54ee324fef2beb246d1804c21522ad8d0b8'
_HISTORICAL_INTENT = '903264f82d71ce0015a61fc55634c006ecd495d22718f6e52162535100d906f8'
_HISTORICAL_GUARD_SLOT = '0548670e2fb0df56d8de707d68526e8385c429f64073deb6e7e0c0691dd8ec22'
_HISTORICAL_FILES = ('native-historical-lease', 'native-verified-input',
                     'control-verified-proof', 'reviewer-verified-intent')


@dataclass(frozen=True)
class _HistoricalCase:
    """One and only one retained original that may use the recovery bridge.

    This is deliberately an allow-list in release source, rather than a
    directory scan or a config supplied pathname.  A future root-sealed packet
    is still required for each case; knowing an original id is never a permit
    to launch it.
    """

    review_original: str
    intent_sha256: str
    guard_slot: str
    root: Path
    author_original: str | None = None
    author_result_sha256: str | None = None
    claim_request_id: str | None = None
    review_lease_id: str | None = None


_HISTORICAL_CASES = (
    _HistoricalCase(_HISTORICAL_REVIEW, _HISTORICAL_INTENT, _HISTORICAL_GUARD_SLOT,
                    _HISTORICAL_ROOT),
    _HistoricalCase(
        '4ca4d6736e1262e248ec6a7b405dd35f88114b385636687f83a9d9ae479772b1',
        '993e0fe1a3ad246e86669676a4fc8d3350e8e8626d1d92ce53f5ae71a42a12bf',
        '47bec62bd8922584d09e442b9039c43f7052d68fba42f3c649c0bb1233fea3d5',
        _HISTORICAL_ROOT / 'UIF-1317',
        'c5478fdcce86058a73f6c588d523836a6a5441904a4818d174f63d1f91c9209e',
        '883061ad5387be3a83813cfebacdcfd5041bcae43eadeb5b73b648690aebca6d',
        '732e6a6bfe605a4bbd2f56359148c35b8dbcd6db07a383092a84bde6aca95475',
        'ordinary-review-84cf44dfaeaf26111ab2a980b5026fa2a2c1020e94d8c0bf63cf10619eb0163d'),
    _HistoricalCase(
        'f7b280d74decccf07f2f663e9ab937e14248eef155466caf784ae0b30dc2f3e1',
        '37a7400f9f1ff2867859159cc06c8690d20df35c05b0409ba4b2fb48e1ac7f4a',
        '01c59d6cceb99ea12e13eccd96801211aca65be0011fbc4ca336f0a472fb24c1',
        _HISTORICAL_ROOT / 'UIF-1341',
        '02ae2122e26d9aecffb1932d2fa905138224fac0b69d4a98275ef7cf6ff02a81',
        '78c1ba6d275550cb6bc22941b45a900fe75680e6aeb7e806c4766878ee4d8e4d',
        '929dadf8316d971a411d30fbdada6421f8ac9499dbe3760e0df59a84df123563',
        'ordinary-review-33a9a45226d911ae481b2ceb890d58d86013e471b81221b2816a1d359872a21a'),
)


def _path(value):
    require(type(value) is str and Path(value).is_absolute() and value != '/'
            and '..' not in Path(value).parts, 'ordinary_foo_reviewer_host_path')
    return Path(value)


def _identity(value):
    require(type(value) is dict and set(value) == {
        'authority_id', 'deployment_sha256', 'policy_sha256', 'session_id'},
        'ordinary_foo_reviewer_host_identity')
    return AuthorityIdentity(**value)


def _endpoint(value):
    require(type(value) is dict and set(value) == {'path', 'uid'},
            'ordinary_foo_reviewer_host_endpoint')
    return OwnerEndpoint(_path(value['path']), value['uid'])


def _assert_auth_reference(path, reviewer_uid):
    """Check the enrolled OAuth reference without reading its contents.

    The retired shared ``/opt`` reference is intentionally not required: the
    approved reviewer account is enrolled in a protected UID-883 home.  This
    validates only the reference and its custody; no credential bytes enter
    the release, config, or process logs.
    """
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == reviewer_uid and info.st_nlink == 1
            and not info.st_mode & 0o077, 'ordinary_foo_reviewer_host_auth_custody')


def _config(*, path=_CONFIG, pin_env=_PIN_ENV):
    pin = pinned_sha(os.environ.get(pin_env, ''))
    value = protected_record(path)
    require(type(value) is dict and value.get('schema') == _SCHEMA and digest(value) == pin,
            'ordinary_foo_reviewer_host_pin')
    return value


def _sealed_json(path, *, limit=32768):
    """Read one root-created packet without following a replacement link."""
    require(path.is_absolute() and _HISTORICAL_ROOT in path.parents,
            'ordinary_foo_reviewer_historical_path')
    # A nested retained case adds a directory below the common root.  Check
    # every parent from that case directory through the existing common root
    # and its two established custody anchors; checking only the leaf would
    # permit a group-writable common root to replace the sealed child.
    parents = []
    parent = path.parent
    anchor = _HISTORICAL_ROOT.parent.parent
    while True:
        parents.append(parent)
        if parent == anchor:
            break
        parent = parent.parent
    for parent in parents:
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                'ordinary_foo_reviewer_historical_custody')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        raw = stream.read(limit + 1)
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == 0o444 and 0 < len(raw) <= limit,
            'ordinary_foo_reviewer_historical_custody')
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        raise Hold('ordinary_foo_reviewer_historical_json') from None
    require(type(value) is dict, 'ordinary_foo_reviewer_historical_json')
    return raw, value


def _packet_path(case):
    require(type(case) is _HistoricalCase, 'ordinary_foo_reviewer_historical_case')
    return case.root / 'first-guarded-unstarted.json'


def _find_historical_case(requested_pin):
    """Find a packet only by a supplied immutable pin in the bounded allow-list."""
    requested_pin = pinned_sha(requested_pin)
    for case in _HISTORICAL_CASES:
        try:
            raw, packet = _sealed_json(_packet_path(case))
        except FileNotFoundError:
            # An unprovisioned future case is not a substitute for another
            # packet.  Continue only to find the independently supplied pin.
            continue
        if sha256(raw).hexdigest() == requested_pin:
            return case, raw, packet
    raise Hold('ordinary_foo_reviewer_historical_packet_pin')


def historical_review_packet_root(packet):
    """Return the one release-fixed root corresponding to a verified packet."""
    require(type(packet) is dict, 'ordinary_foo_reviewer_historical_packet')
    for case in _HISTORICAL_CASES:
        if packet.get('review_original') == case.review_original:
            return case.root
    raise Hold('ordinary_foo_reviewer_historical_packet')


def read_foo_historical_review_packet(requested_pin):
    """Verify one root-observed retained packet for Native and Reviewer.

    The caller contributes only its pin.  It cannot select a path, an
    original, or a replacement author result.
    """
    requested_pin = pinned_sha(requested_pin)
    # The sealed packet records the predecessor that created this never-started
    # intent.  The enrolled candidate that consumes it deliberately has a new
    # release binding; its assembly is authenticated separately by the normal
    # host binding below.  What must remain continuous is the reviewer realm
    # and no-write profile, not the predecessor release digest.
    case, raw, packet = _find_historical_case(requested_pin)
    packet_keys = {'schema', 'review_original', 'bootstrap_sha256',
                   'release_binding_sha256', 'reviewer_profile_sha256', 'coordinator_epoch',
                   'invocation', 'request_sha256', 'evidence_sha256', 'scope_sha256',
                   'evidence_packet_pins', 'guard', 'native', 'reviewer'}
    require(sha256(raw).hexdigest() == requested_pin
            and set(packet) == (packet_keys if case.author_original is None else packet_keys | {'pool'})
            and packet['schema'] in (_HISTORICAL_SCHEMA, 'uif.bootstrap-historical-review-unstarted/2')
            and packet['review_original'] == case.review_original
            and packet['release_binding_sha256'] == _HISTORICAL_RELEASE
            and packet['reviewer_profile_sha256'] == _HISTORICAL_PROFILE
            and type(packet['guard']) is dict
            and packet['guard'].get('observer_uid') == 0
            and packet['guard'].get('controller_uid') == 879
            and packet['guard'].get('slot') == case.guard_slot
            and packet['guard'].get('slot_absent') is True
            and type(packet['guard'].get('prior_original_read')) is str
            and bool(packet['guard']['prior_original_read']),
            'ordinary_foo_reviewer_historical_packet')
    if case.root == _HISTORICAL_ROOT:
        require(packet['guard'] == {'observer_uid': 0, 'controller_uid': 879,
                    'slot': _HISTORICAL_GUARD_SLOT, 'slot_absent': True,
                    'prior_original_read': '01a232f7-d6d2-1ffa-4b94-356e9d890833'},
                'ordinary_foo_reviewer_historical_packet')
    pins = packet['evidence_packet_pins']
    require(type(pins) is dict and set(pins) == set(_HISTORICAL_FILES),
            'ordinary_foo_reviewer_historical_pins')
    files = {}
    for name in _HISTORICAL_FILES:
        raw_file, value = _sealed_json(case.root / (name + '.json'))
        require(sha256(raw_file).hexdigest() == pinned_sha(pins[name]),
                'ordinary_foo_reviewer_historical_pins')
        files[name] = value
    request = files['reviewer-verified-intent'].get('request')
    control = files['control-verified-proof']
    native = files['native-verified-input']
    lease = files['native-historical-lease']
    require(type(request) is dict and files['reviewer-verified-intent'].get('bootstrap_sha256')
                == packet['bootstrap_sha256']
            and files['reviewer-verified-intent'].get('evaluation_intent_sha256') == case.intent_sha256
            and request.get('original_id') == case.review_original
            and request.get('evaluator_profile_sha256') == _HISTORICAL_PROFILE
            and request.get('evidence_sha256') == packet['evidence_sha256']
            and request.get('signal', {}).get('scope_sha256') == packet['scope_sha256']
            and request.get('signal', {}).get('fence', {}).get('coordinator_epoch') == packet['coordinator_epoch']
            and packet['request_sha256'] == digest(request)
            and native.get('schema') == 'uif.bootstrap-historical-review-input/1'
            and native.get('review_original') == case.review_original
            and control.get('schema') == 'uif.bootstrap-historical-review-proof/1'
            and control.get('review_original') == case.review_original and control.get('no_write') is True
            and lease.get('schema') == 'uif.bootstrap-historical-review-lease/1'
            and lease.get('bootstrap_sha256') == packet['bootstrap_sha256'],
            'ordinary_foo_reviewer_historical_packet')
    if case.author_original is not None:
        # These two additional originals have been observed as retained Native
        # output only.  Their sealed packet must bind that exact observed author
        # result and current signal before the reviewer can see the request.
        require(packet['schema'] == 'uif.bootstrap-historical-review-unstarted/2'
                and type(packet['native']) is dict
                and packet['native'].get('author_original') == case.author_original
                and packet['native'].get('author_result_sha256') == case.author_result_sha256
                and native.get('native_original') == case.author_original
                and native.get('result_sha256') == case.author_result_sha256
                and control.get('claim_request_id') == case.claim_request_id
                and request.get('signal', {}).get('claim_request_id') == case.claim_request_id
                and native.get('signal_sha256') == digest(request.get('signal'))
                and packet['pool'] == {
                    'controller_uid': 879, 'review_lease_id': case.review_lease_id,
                    'reservation_absent': True, 'projection_absent': True,
                    'terminal_absent': True},
                'ordinary_foo_reviewer_historical_retained_native')
    return packet, request, control, native


def _historical_binding(material, requested_pin, *, observe_prefork=None):
    """Return the root-observed UIF-1349 first-launch bridge, or None."""
    if requested_pin is None:
        return None
    require(material.profile_sha256 == _HISTORICAL_PROFILE
            and material.custody.reviewer_uid == 883, 'ordinary_foo_reviewer_historical_release')
    packet, request, control, native = read_foo_historical_review_packet(requested_pin)
    case_root = historical_review_packet_root(packet)
    case = next(case for case in _HISTORICAL_CASES if case.root == case_root)
    require(observe_prefork is None or callable(observe_prefork),
            'ordinary_foo_reviewer_historical_prefork_binding')
    reviewer = _identity(request.get('reviewer'))
    owner = _identity(control.get('control_identity'))
    require(owner != material.custody.reviewer, 'ordinary_foo_reviewer_historical_owner')
    require(native.get('authority_installation_sha256') == material.installation_sha256
            and reviewer == material.custody.reviewer
            and (owner.authority_id, owner.deployment_sha256, owner.policy_sha256)
                == (reviewer.authority_id, reviewer.deployment_sha256, reviewer.policy_sha256),
            'ordinary_foo_reviewer_historical_realm')

    def observe(review, intent_sha256):
        if (type(review) is not ReviewEvaluationRequest or intent_sha256 != case.intent_sha256
                or review.original_id != case.review_original
                or asdict(review) != request):
            return None
        absent = packet['reviewer'].get('absent_members')
        require(packet['reviewer'].get('role') == 'reviewer'
                and packet['reviewer'].get('uid') == material.custody.reviewer_uid
                and packet['reviewer'].get('evaluation_intent_sha256') == case.intent_sha256
                and type(absent) is list and all(type(name) is str and '/' not in name
                and not (material.custody.directory / name).exists() for name in absent),
                'ordinary_foo_reviewer_historical_recheck')
        return FirstGuardedRecoveryEvidence(owner, review, intent_sha256,
            review.evidence_sha256, review.evaluator_profile_sha256, True, True, True)

    def reserve(evidence):
        if (type(evidence) is not FirstGuardedRecoveryEvidence
                or evidence.owner != owner or asdict(evidence.request) != request
                or evidence.intent_sha256 != case.intent_sha256):
            return None
        require(os.getuid() == os.geteuid() == material.custody.reviewer_uid,
                'ordinary_foo_reviewer_historical_writer')
        record = {'schema': 'uif.ordinary-first-guarded-bootstrap/1',
                  'packet_sha256': requested_pin, 'original_id': case.review_original,
                  'intent_sha256': case.intent_sha256, 'request_sha256': packet['request_sha256']}
        retained = _retain_handoff_original(material.custody.directory,
            case.review_original + '.first-guarded-bootstrap', wire(record), 8192)
        return FirstGuardedBootstrapEligibility(owner, case.review_original, case.intent_sha256,
            evidence.evidence_sha256, evidence.evaluator_profile_sha256,
            retained.producer_sha256, retained.created)

    confirm_prefork = None
    if case.review_original == _HISTORICAL_REVIEW and observe_prefork is not None:
        def confirm_prefork(candidate):
            # The original bootstrap bytes have just been checked by reserve.
            # An old packet or a missing local verdict cannot by itself reopen
            # it. Only the enrolled Controller's exact current Guard read can.
            return asdict(candidate) == request and observe_prefork(candidate) is True

    return FirstGuardedRecoveryBinding(owner, observe, reserve, case.review_original,
                                       confirm_prefork)


@dataclass(frozen=True)
class ReviewerGuardBroker:
    """Real ports supplied by the protected enrolled guard runtime.

    ``build_decision`` must make a ``ReviewerAuthoredDecision`` from the
    exact current reservation/projection and the live App Server turn IDs.
    This is purposefully not a generic parser or a final-message adapter.
    """

    resolve_launch: object
    read_projection: object
    prepare_guarded: object
    resolve_current: object
    resource_check: object
    runner_provenance: object
    review_prompt: object
    project_active: object
    run_guarded_decision: object
    recover_guarded: object
    wait_for_terminal_projection: object
    build_decision: object
    observe_prefork: object = None
    resume_prefork: object = None

    def __post_init__(self):
        require(all(callable(item) for item in (
            self.resolve_launch, self.read_projection, self.prepare_guarded,
            self.resolve_current, self.resource_check, self.runner_provenance,
            self.review_prompt, self.project_active, self.run_guarded_decision,
            self.recover_guarded,
            self.wait_for_terminal_projection,
            self.build_decision,
        )) and (self.observe_prefork is None or callable(self.observe_prefork))
                and (self.resume_prefork is None or callable(self.resume_prefork)
                     and callable(self.observe_prefork)),
                'ordinary_foo_reviewer_guard_broker')


class ReviewerStockCodexRunner:
    """Guard-owned producer that authors only a structured current decision."""

    def __init__(self, stock, broker):
        require(type(stock) is StockCodexBinding and type(broker) is ReviewerGuardBroker,
                'ordinary_foo_reviewer_stock_binding')
        self._stock = stock
        self._broker = broker
        self._author = None

    def provenance(self, mode):
        require(mode == 'read-only', 'ordinary_foo_reviewer_stock_mode')
        return self._broker.runner_provenance(mode)

    def install_decision_callback(self, author):
        require(callable(author) and self._author is None,
                'ordinary_foo_reviewer_stock_callback')
        self._author = author

    def read_decision_callback(self):
        return self._author

    def recover_guarded(self, request):
        outcome = self._broker.recover_guarded(request)
        if outcome is None:
            return None
        require(callable(self._author) and type(outcome) is dict
                and set(outcome) == {'accepted','thread_id','turn_id'},
                'ordinary_foo_reviewer_stock_recovery')
        self._author(self._broker.build_decision(request=request, **outcome))
        return outcome

    def run(self, *, workspace, directory, request, mode, stop, resource_check, model, effort):
        """Run one guarded review; exit/logs have no return decision channel."""
        del directory, effort
        require(mode == 'read-only' and isinstance(workspace, Path)
                and callable(stop) and callable(resource_check) and not stop(),
                'ordinary_foo_reviewer_stock_run')
        author = self._author
        require(callable(author), 'ordinary_foo_reviewer_stock_callback')
        # The enrolled guard owns admission.  A false result is a hold, not a
        # reviewer rejection; only the typed App Server response reaches author.
        require(resource_check() is not False and self._broker.resource_check() is not False,
                'ordinary_foo_reviewer_stock_capacity')
        # The App Server must execute *inside* the controller-owned typed
        # helper child.  A local UID-883 socket connection followed by an
        # unrelated helper observation is not same-run evidence.  The fixed
        # broker therefore performs the guarded dispatch and returns only the
        # current structured event it captured from that child.
        outcome = self._broker.run_guarded_decision(
            request=request, workspace=workspace, model=model, stop=stop)
        require(type(outcome) is dict and set(outcome) == {'accepted', 'thread_id', 'turn_id'}
                and type(outcome['accepted']) is bool and all(type(outcome[key]) is str and outcome[key]
                for key in ('thread_id', 'turn_id')) and not stop(),
                'ordinary_foo_reviewer_stock_decision_missing')
        # App Server completion is deliberately insufficient.  The protected
        # guard blocks here until its exact reservation has exited cleanly and
        # its projection/terminal/manifest bytes are available for the author
        # to validate again through read_projection.
        require(self._broker.wait_for_terminal_projection(request) is not None,
                'ordinary_foo_reviewer_stock_projection')
        require(self._author is author and not stop(),
                'ordinary_foo_reviewer_stock_callback_changed')
        author(self._broker.build_decision(request=request, **outcome))
        return outcome


def _material(value):
    try:
        required = {
            'schema', 'release_binding_sha256', 'installation_sha256', 'profile_sha256',
            'control_uid', 'projects', 'native_completion_endpoint', 'custody',
            'auth_reference', 'stock_codex', 'controller_guard_endpoint', 'runner_provenance'}
        optional = {'historical_first_guarded_sha256', 'control_review_ready_endpoint',
                    'resume_reserved_prefork'}
        require(required <= set(value) <= required | optional,
                'ordinary_foo_reviewer_host_shape')
        custody = value['custody']
        require(type(custody) is dict and set(custody) == {
            'directory', 'reviewer', 'reviewer_uid', 'native_uid'},
            'ordinary_foo_reviewer_host_custody')
        material = FooReviewerMaterial(
            release_binding_sha256=pinned_sha(value['release_binding_sha256']),
            installation_sha256=pinned_sha(value['installation_sha256']),
            custody=ReviewCustody(_path(custody['directory']), _identity(custody['reviewer']),
                                  custody['reviewer_uid'], custody['native_uid']),
            profile_sha256=pinned_sha(value['profile_sha256']), control_uid=value['control_uid'],
            projects=tuple(value['projects']), native_completion_endpoint=_endpoint(value['native_completion_endpoint']),
            control_review_ready_endpoint=(
                _endpoint(value['control_review_ready_endpoint'])
                if 'control_review_ready_endpoint' in value else None),
            resume_reserved_prefork=value.get('resume_reserved_prefork', False))
        auth = _path(value['auth_reference'])
        _assert_auth_reference(auth, material.custody.reviewer_uid)
        stock = value['stock_codex']
        require(type(stock) is dict and set(stock) == {
            'auth_scope_id', 'model', 'user_id', 'plan_type', 'socket_path', 'included_only'},
            'ordinary_foo_reviewer_host_stock')
        return material, StockCodexBinding(
            auth_scope_id=stock['auth_scope_id'],
            route=StockCodexRoute(stock['model'], stock['user_id'], stock['plan_type']),
            socket_path=_path(stock['socket_path']), included_only=stock['included_only']), \
            _endpoint(value['controller_guard_endpoint']), value['runner_provenance'], \
            value.get('historical_first_guarded_sha256')
    except Hold:
        raise
    except (KeyError, TypeError, ValueError):
        raise Hold('ordinary_foo_reviewer_host_shape') from None


def _fixed_broker(material, endpoint, provenance, *, include_prefork=False):
    prepare, observe, start, *prefork = bind_controller_review_guard_client(
        endpoint=endpoint, reviewer_uid=material.custody.reviewer_uid, control_uid=endpoint.uid,
        release_sha256=material.release_binding_sha256, profile_sha256=material.profile_sha256,
        include_prefork=include_prefork or material.resume_reserved_prefork,
        include_resume=material.resume_reserved_prefork)
    prepared, by_runner, proofs = {}, {}, {}

    def ensure(request, current=None):
        """Adapt the controller guard's two-argument evaluator port.

        ``current`` is independently authenticated by the guarded evaluator.
        The controller transport intentionally recomputes the guard only from
        its exact request, but still receives the second argument so the
        installed adapter has the evaluator's real arity.  The cached launch
        is keyed only by its immutable review original and is checked again
        against the exact request before it is returned.
        """
        value = prepared.get(request.original_id)
        if value is None:
            value = prepare(request, current); prepared[request.original_id] = value
            by_runner[digest(value.runner_request)] = request
        require(value.evaluation == request, 'ordinary_foo_reviewer_host_guard')
        return value

    def resolve_launch(request):
        record = ensure(request).runner_request
        require(type(record) is dict and all(key in record for key in
                ('launch_sha256', 'lease_id', 'role_policy_sha256')),
                'ordinary_foo_reviewer_host_guard')
        return GuardedNoWriteLaunch(request, record['launch_sha256'], record['lease_id'],
                                    record['role_policy_sha256'])

    def read_projection(reservation):
        proof = observe(reservation.request)
        if proof is not None:
            require(proof.launch.request == reservation.request
                    and proof.launch.run_id == reservation.evaluator_run_id,
                    'ordinary_foo_reviewer_host_guard')
            proofs[reservation.request.original_id] = proof
        return proof

    def run_guarded_decision(*, request, workspace, model, stop):
        del workspace, model
        require(type(request) is dict and digest(request) in by_runner,
                'ordinary_foo_reviewer_host_guard')
        request = by_runner[digest(request)]
        start(request)
        proof = read_projection(GuardedEvaluatorReservation(request, resolve_launch(request).run_id))
        require(proof is not None and not stop(), 'ordinary_foo_reviewer_host_guard')
        event = read_guarded_review_decision(proof)
        return {key:event[key] for key in ('accepted','thread_id','turn_id')}

    def wait(request):
        if type(request) is dict:
            require(digest(request) in by_runner, 'ordinary_foo_reviewer_host_guard')
            request = by_runner[digest(request)]
        return proofs.get(request.original_id) or read_projection(
            GuardedEvaluatorReservation(request, resolve_launch(request).run_id))

    def recover(request):
        proof = observe(request)
        if proof is None:
            return None
        require(proof.launch.request == request, 'ordinary_foo_reviewer_host_guard')
        proofs[request.original_id] = proof
        event = read_guarded_review_decision(proof)
        return {key:event[key] for key in ('accepted','thread_id','turn_id')}

    def build_decision(*, request, accepted, thread_id, turn_id):
        del turn_id
        if type(request) is dict:
            require(digest(request) in by_runner, 'ordinary_foo_reviewer_host_guard')
            request = by_runner[digest(request)]
        proof = proofs.get(request.original_id)
        require(proof is not None and proof.stopped.evaluator_session == thread_id,
                'ordinary_foo_reviewer_host_guard')
        return ReviewerAuthoredDecision(request.original_id, proof.launch.run_id, request.evidence_sha256,
            proof.stopped.terminal_sha256, proof.stopped.outputs_sha256,
            proof.returned_projection_sha256, thread_id, accepted)

    return ReviewerGuardBroker(resolve_launch, read_projection, ensure,
        bind_native_completion_result_client(endpoint=material.native_completion_endpoint,
            owner_uid=material.custody.reviewer_uid, release_sha256=material.release_binding_sha256),
        lambda: True, lambda mode: provenance, lambda request: '', lambda request: True,
        run_guarded_decision, recover, wait, build_decision,
        prefork[0] if prefork else None, prefork[1] if material.resume_reserved_prefork else None)


def _prepared_scope(broker, request, prepared):
    """Check the prospective slot without traversing the helper's private host path."""
    require(type(prepared) is PreparedGuardedEvaluation and prepared.evaluation == request,
            'ordinary_foo_reviewer_host_prepared_scope')
    launch = broker.resolve_launch(request)
    require(type(launch) is GuardedNoWriteLaunch and launch.request == request
            and launch.launch_sha256 == prepared.runner_request.get('launch_sha256')
            and launch.role_policy_sha256 == prepared.role_policy_sha256,
            'ordinary_foo_reviewer_host_prepared_scope')
    slot = digest({'schema': 'uif-role-slot/2', 'lease_id': launch.lease_id})
    root = _REVIEW_ROOT / slot
    workspace = _path(prepared.workspace)
    directory = _path(prepared.directory)
    workspace_key = workspace.name
    qualified_key = (re.fullmatch(r'UIF-[1-9][0-9]{0,11}', workspace_key) is not None
                     or (re.fullmatch(r'ledger-[0-9a-f]{64}', workspace_key) is not None
                         and prepared.runner_request.get('workspace_key') == workspace_key))
    return (qualified_key
            and workspace == root / 'workspaces' / workspace.name
            and directory == root / 'attempts' / f'review-{workspace.name}-{slot[:16]}')


def _load_reviewer_host_binding(*, assembly, broker, config_path, config_pin_env,
                                recovery):
    material, stock, endpoint, provenance, historical_pin = _material(
        _config(path=config_path, pin_env=config_pin_env))
    require(not material.resume_reserved_prefork or not recovery and historical_pin is None,
            'ordinary_foo_reviewer_host_reserved_prefork_scope')
    require(os.getuid() == os.geteuid() == material.custody.reviewer_uid == 883
            and assembly.role == 'reviewer' and assembly.uid == material.custody.reviewer_uid
            and assembly.release_sha256 == material.release_binding_sha256
            and assembly.installation_sha256 == material.installation_sha256,
            'ordinary_foo_reviewer_host_assembly')
    wake = material.control_review_ready_endpoint
    if wake is not None:
        observer = dict(assembly.endpoints).get('verdict-read')
        require(not recovery and observer is not None
                and wake.path == observer.path.parent.parent / 'control/review-ready.sock',
                'ordinary_foo_reviewer_host_settlement_wake')
    if recovery:
        endpoints = dict(assembly.endpoints)
        require(historical_pin is not None
                and assembly.schema == 'uif.ordinary-role-assembly/3'
                and dict(assembly.peer_uids) == {
                    'review': 1000, 'terminal-receipt': 883, 'verdict-read': 983}
                and material.native_completion_endpoint.path
                    == _RECOVERY_ROOT / 'native/review-read.sock'
                and endpoint.path == _RECOVERY_ROOT / 'controller/review-guard.sock'
                and endpoints == {
                    'review': OwnerEndpoint(_RECOVERY_ROOT / 'reviewer/review.sock', 883),
                    'terminal-receipt': OwnerEndpoint(
                        _RECOVERY_ROOT / 'reviewer/terminal-receipt.sock', 883),
                    'verdict-read': OwnerEndpoint(
                        _RECOVERY_ROOT / 'reviewer/verdict-read.sock', 883),
                }, 'ordinary_foo_reviewer_historical_recovery_endpoints')
        # This is deliberately the one sealed packet.  Reading validates the
        # exact realm, profile and root custody before any listener binds.
        read_foo_historical_review_packet(historical_pin)
    if broker is None:
        broker = _fixed_broker(material, endpoint, provenance, include_prefork=recovery)
    require(type(broker) is ReviewerGuardBroker, 'ordinary_foo_reviewer_guard_broker')
    runner = ReviewerStockCodexRunner(stock, broker)
    return material, FooReviewerSources(
        broker.resolve_launch, broker.read_projection, runner, broker.prepare_guarded,
        broker.resolve_current, broker.resource_check,
        runner.install_decision_callback, runner.read_decision_callback, runner.recover_guarded,
        lambda request, prepared: _prepared_scope(broker, request, prepared),
        _historical_binding(material, historical_pin,
                            observe_prefork=broker.observe_prefork if recovery else None),
        broker.observe_prefork if material.resume_reserved_prefork else None,
        broker.resume_prefork if material.resume_reserved_prefork else None)


def load_reviewer_host_binding(*, assembly, broker=None):
    """Build the site ports from a separately pinned config and live guard.

    The installed reviewer service must pass its authenticated broker at role
    startup.  In particular, configuration cannot replace guarded projection
    observation with a file, a legacy result, or a callable name.
    """
    require(type(assembly) is EnrolledAssembly, 'ordinary_foo_reviewer_guard_broker')
    return _load_reviewer_host_binding(assembly=assembly, broker=broker,
        config_path=_CONFIG, config_pin_env=_PIN_ENV, recovery=False)


def load_historical_recovery_reviewer_host_binding(*, assembly, broker=None):
    """Load the separately pinned, one-packet recovery reviewer."""
    require(type(assembly) is EnrolledAssembly, 'ordinary_foo_reviewer_guard_broker')
    return _load_reviewer_host_binding(assembly=assembly, broker=broker,
        config_path=_RECOVERY_CONFIG, config_pin_env=_RECOVERY_PIN_ENV, recovery=True)
