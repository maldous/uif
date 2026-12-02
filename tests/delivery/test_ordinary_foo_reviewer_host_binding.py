from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import ordinary_foo_reviewer_host_binding as host
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationRequest
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding
import test_ordinary_review_evidence as fixtures


class ReviewerHostBindingTest(unittest.TestCase):
    def setUp(self):
        identity = {'authority_id':'a', 'deployment_sha256':'3'*64,
                    'policy_sha256':'4'*64, 'session_id':'review'}
        self.data = {
            'schema':'uif.ordinary-foo-reviewer-host/1', 'release_binding_sha256':'1'*64,
            'installation_sha256':'2'*64, 'profile_sha256':'5'*64, 'control_uid':983,
            'projects':['UIF', 'OffMenu'],
            'native_completion_endpoint':{'path':'/run/uif/review-read.sock','uid':1000},
            'custody':{'directory':'/private/reviewer','reviewer':identity,
                       'reviewer_uid':883,'native_uid':1000},
            'auth_reference':'/opt/uif-stokowski/auth/review.json',
            'controller_guard_endpoint':{'path':'/run/uif/review-guard.sock','uid':879},
            'runner_provenance':{'runner':'guarded-stock-child'},
            'historical_first_guarded_sha256':None,
            'stock_codex':{'auth_scope_id':'review-scope','model':'approved-model',
                           'user_id':'review-user','plan_type':'plus',
                           'socket_path':'/run/uif/codex.sock','included_only':True}}
        self.assembly = EnrolledAssembly('reviewer',883,883,'1'*64,'2'*64,
            (('review',OwnerEndpoint(Path('/run/uif/review.sock'),883)),
             ('terminal-receipt',OwnerEndpoint(Path('/run/uif/terminal.sock'),883)),
             ('verdict-read',OwnerEndpoint(Path('/run/uif/reviewer/verdict.sock'),883))),
            'uif.ordinary-role-assembly/3',
            (('review',1000),('terminal-receipt',883),('verdict-read',983)))
        self.broker = host.ReviewerGuardBroker(*([Mock()] * 12))

    def test_binds_only_pinned_config_and_live_guard_broker(self):
        class StubStock:
            def __init__(self, **kwargs): self.kwargs = kwargs
        with patch.object(host, 'protected_record', return_value=self.data), \
             patch.object(host, '_assert_auth_reference'), \
             patch.object(host, 'StockCodexBinding', StubStock), \
             patch.object(host.os, 'getuid', return_value=883), \
             patch.object(host.os, 'geteuid', return_value=883), \
             patch.dict(os.environ, {host._PIN_ENV:digest(self.data)}, clear=False):
            material, sources = host.load_reviewer_host_binding(
                assembly=self.assembly, broker=self.broker)
        self.assertEqual(material.custody.reviewer_uid, 883)
        self.assertIsInstance(sources.host_runner, host.ReviewerStockCodexRunner)
        self.assertIs(sources.resolve_current, self.broker.resolve_current)
        self.assertIsNone(sources.first_guarded_recovery)

    def test_wires_only_the_host_built_historical_recovery(self):
        class StubStock:
            def __init__(self, **kwargs): pass
        recovery = object()
        data = {**self.data, 'historical_first_guarded_sha256': 'f' * 64}
        with patch.object(host, 'protected_record', return_value=data), \
             patch.object(host, '_assert_auth_reference'), \
             patch.object(host, 'StockCodexBinding', StubStock), \
             patch.object(host, '_historical_binding', return_value=recovery) as binding, \
             patch.object(host.os, 'getuid', return_value=883), \
             patch.object(host.os, 'geteuid', return_value=883), \
             patch.dict(os.environ, {host._PIN_ENV:digest(data)}, clear=False):
            _, sources = host.load_reviewer_host_binding(assembly=self.assembly, broker=self.broker)
        binding.assert_called_once()
        self.assertIs(sources.first_guarded_recovery, recovery)

    def test_config_cannot_provide_callbacks_or_bypass_pin(self):
        changed = {**self.data, 'callbacks': {}}
        with patch.object(host, 'protected_record', return_value=changed), \
             patch.dict(os.environ, {host._PIN_ENV:digest(changed)}, clear=False):
            with self.assertRaisesRegex(Hold, 'host_shape'):
                host.load_reviewer_host_binding(assembly=self.assembly, broker=self.broker)
        with self.assertRaisesRegex(Hold, 'guard_broker'):
            host.load_reviewer_host_binding(assembly=object(), broker=None)

    def test_existing_config_without_historical_field_remains_valid(self):
        class StubStock:
            def __init__(self, **kwargs): pass
        old = dict(self.data); old.pop('historical_first_guarded_sha256')
        with patch.object(host, 'protected_record', return_value=old), \
             patch.object(host, '_assert_auth_reference'), \
             patch.object(host, 'StockCodexBinding', StubStock), \
             patch.object(host.os, 'getuid', return_value=883), \
             patch.object(host.os, 'geteuid', return_value=883), \
             patch.dict(os.environ, {host._PIN_ENV:digest(old)}, clear=False):
            _, sources = host.load_reviewer_host_binding(assembly=self.assembly, broker=self.broker)
        self.assertIsNone(sources.first_guarded_recovery)

    def test_pinned_config_accepts_only_a_current_control_review_ready_endpoint(self):
        class StubStock:
            def __init__(self, **kwargs): pass
        current = {**self.data, 'control_review_ready_endpoint': {
            'path': '/run/uif/control/review-ready.sock', 'uid': 983}}
        with patch.object(host, 'protected_record', return_value=current), \
             patch.object(host, '_assert_auth_reference'), \
             patch.object(host, 'StockCodexBinding', StubStock), \
             patch.object(host.os, 'getuid', return_value=883), \
             patch.object(host.os, 'geteuid', return_value=883), \
             patch.dict(os.environ, {host._PIN_ENV:digest(current)}, clear=False):
            material, _ = host.load_reviewer_host_binding(assembly=self.assembly, broker=self.broker)
        self.assertEqual(material.control_review_ready_endpoint,
                         OwnerEndpoint(Path('/run/uif/control/review-ready.sock'), 983))
        with patch.object(host, 'protected_record', return_value=current), \
             patch.object(host, '_assert_auth_reference'), \
             patch.object(host, 'StockCodexBinding', StubStock), \
             patch.object(host.os, 'getuid', return_value=883), \
             patch.object(host.os, 'geteuid', return_value=883), \
             patch.dict(os.environ, {host._RECOVERY_PIN_ENV:digest(current)}, clear=False):
            with self.assertRaisesRegex(Hold, 'host_settlement_wake'):
                host.load_historical_recovery_reviewer_host_binding(assembly=self.assembly, broker=self.broker)
        foreign = {**current, 'control_review_ready_endpoint': {
            'path': '/run/uif/control-review-ready.sock', 'uid': 879}}
        with patch.object(host, 'protected_record', return_value=foreign), \
             patch.dict(os.environ, {host._PIN_ENV:digest(foreign)}, clear=False):
            with self.assertRaisesRegex(Hold, 'site_control_wake'):
                host.load_reviewer_host_binding(assembly=self.assembly, broker=self.broker)

    def test_candidate_release_can_consume_predecessor_pinned_absence_packet(self):
        reviewer = {'authority_id':'realm', 'deployment_sha256':'a'*64,
                    'policy_sha256':'b'*64, 'session_id':'uif-review'}
        request = {'original_id':host._HISTORICAL_REVIEW, 'evidence_sha256':'c'*64,
                   'evaluator_profile_sha256':host._HISTORICAL_PROFILE, 'reviewer':reviewer,
                   'signal':{'scope_sha256':'d'*64, 'fence':{'coordinator_epoch':2}}}
        packet = {'schema':host._HISTORICAL_SCHEMA, 'review_original':host._HISTORICAL_REVIEW,
            'bootstrap_sha256':'e'*64, 'release_binding_sha256':host._HISTORICAL_RELEASE,
            'reviewer_profile_sha256':host._HISTORICAL_PROFILE, 'coordinator_epoch':2,
            'invocation':'x', 'request_sha256':digest(request), 'evidence_sha256':'c'*64,
            'scope_sha256':'d'*64, 'evidence_packet_pins':{},
            'guard':{'observer_uid':0,'controller_uid':879,'slot':host._HISTORICAL_GUARD_SLOT,
                     'slot_absent':True,'prior_original_read':'01a232f7-d6d2-1ffa-4b94-356e9d890833'},
            'native':{}, 'reviewer':{'role':'reviewer','uid':883,
                'evaluation_intent_sha256':host._HISTORICAL_INTENT,'absent_members':[]}}
        values = {
            'reviewer-verified-intent':{'bootstrap_sha256':'e'*64,
                'evaluation_intent_sha256':host._HISTORICAL_INTENT,'request':request},
            'control-verified-proof':{'schema':'uif.bootstrap-historical-review-proof/1',
                'review_original':host._HISTORICAL_REVIEW,'no_write':True,'control_identity':{
                    **reviewer, 'session_id':'control'}},
            'native-verified-input':{'schema':'uif.bootstrap-historical-review-input/1',
                'review_original':host._HISTORICAL_REVIEW, 'authority_installation_sha256':'1'*64},
            'native-historical-lease':{'schema':'uif.bootstrap-historical-review-lease/1',
                'bootstrap_sha256':'e'*64}}
        raw = {name: name.encode() for name in host._HISTORICAL_FILES}
        packet['evidence_packet_pins'] = {name:sha256(raw[name]).hexdigest() for name in raw}
        candidate = host.FooReviewerMaterial('f'*64, '1'*64,
            host.ReviewCustody(Path('/private/reviewer'), AuthorityIdentity(**reviewer), 883, 1000),
            host._HISTORICAL_PROFILE, 983, ('UIF',),
            OwnerEndpoint(Path('/run/uif/review-read.sock'), 1000))
        def sealed(path):
            if path == host._HISTORICAL_PACKET:
                return b'packet', packet
            name = path.stem
            return raw[name], values[name]
        with patch.object(host, '_sealed_json', side_effect=sealed):
            binding = host._historical_binding(candidate, sha256(b'packet').hexdigest())
        self.assertIsNotNone(binding)

    def test_retained_case_requires_its_exact_author_result_and_fixed_root(self):
        case = host._HISTORICAL_CASES[1]
        reviewer = {'authority_id':'realm', 'deployment_sha256':'a'*64,
                    'policy_sha256':'b'*64, 'session_id':'uif-review'}
        signal = {'scope_sha256':'d'*64, 'claim_request_id':case.claim_request_id,
                  'fence':{'coordinator_epoch':2}}
        request = {'original_id':case.review_original, 'evidence_sha256':'c'*64,
                   'evaluator_profile_sha256':host._HISTORICAL_PROFILE, 'reviewer':reviewer,
                   'signal':signal}
        packet = {'schema':'uif.bootstrap-historical-review-unstarted/2',
            'review_original':case.review_original, 'bootstrap_sha256':'e'*64,
            'release_binding_sha256':host._HISTORICAL_RELEASE,
            'reviewer_profile_sha256':host._HISTORICAL_PROFILE, 'coordinator_epoch':2,
            'invocation':'x', 'request_sha256':digest(request), 'evidence_sha256':'c'*64,
            'scope_sha256':'d'*64, 'evidence_packet_pins':{},
            'guard':{'observer_uid':0,'controller_uid':879,'slot':case.guard_slot,
                     'slot_absent':True,'prior_original_read':'sealed-observation'},
            'native':{'author_original':case.author_original,
                      'author_result_sha256':case.author_result_sha256},
            'pool':{'controller_uid':879,'review_lease_id':case.review_lease_id,
                    'reservation_absent':True,'projection_absent':True,'terminal_absent':True},
            'reviewer':{'role':'reviewer','uid':883,
                'evaluation_intent_sha256':case.intent_sha256,'absent_members':[]}}
        values = {
            'reviewer-verified-intent':{'bootstrap_sha256':'e'*64,
                'evaluation_intent_sha256':case.intent_sha256,'request':request},
            'control-verified-proof':{'schema':'uif.bootstrap-historical-review-proof/1',
                'review_original':case.review_original,'no_write':True,
                'claim_request_id':case.claim_request_id,'control_identity':{
                    **reviewer, 'session_id':'control'}},
            'native-verified-input':{'schema':'uif.bootstrap-historical-review-input/1',
                'review_original':case.review_original, 'native_original':case.author_original,
                'result_sha256':case.author_result_sha256, 'signal_sha256':digest(signal),
                'authority_installation_sha256':'1'*64},
            'native-historical-lease':{'schema':'uif.bootstrap-historical-review-lease/1',
                'bootstrap_sha256':'e'*64}}
        raw = {name: name.encode() for name in host._HISTORICAL_FILES}
        packet['evidence_packet_pins'] = {name:sha256(raw[name]).hexdigest() for name in raw}
        def sealed(path):
            if path == case.root / 'first-guarded-unstarted.json':
                return b'new-packet', packet
            if path == host._HISTORICAL_PACKET:
                raise FileNotFoundError(path)
            return raw[path.stem], values[path.stem]
        with patch.object(host, '_sealed_json', side_effect=sealed):
            value = host.read_foo_historical_review_packet(sha256(b'new-packet').hexdigest())
        self.assertEqual(value[0]['review_original'], case.review_original)
        self.assertEqual(host.historical_review_packet_root(value[0]), case.root)
        values['native-verified-input']['result_sha256'] = '0' * 64
        with patch.object(host, '_sealed_json', side_effect=sealed):
            with self.assertRaisesRegex(Hold, 'retained_native'):
                host.read_foo_historical_review_packet(sha256(b'new-packet').hexdigest())

    def test_each_source_qualified_case_observes_and_reserves_only_its_own_intent(self):
        evidence_case = fixtures.OrdinaryReviewEvidenceTest()
        evidence_case.setUp()
        reviewer = evidence_case.reviewer
        material = host.FooReviewerMaterial(
            'f' * 64, '1' * 64,
            host.ReviewCustody(Path('/private/reviewer'), reviewer, 883, 1000),
            host._HISTORICAL_PROFILE, 983, ('UIF',),
            OwnerEndpoint(Path('/run/uif/review-read.sock'), 1000))
        retained = Mock(return_value=SimpleNamespace(producer_sha256='d' * 64, created=True))
        for case in host._HISTORICAL_CASES[1:]:
            review = ReviewEvaluationRequest(case.review_original, 'c' * 64,
                evidence_case.signal, reviewer, host._HISTORICAL_PROFILE)
            request = host.asdict(review)
            owner = AuthorityIdentity(reviewer.authority_id, reviewer.deployment_sha256,
                                      reviewer.policy_sha256, 'control')
            packet = {'request_sha256': digest(request), 'reviewer': {
                'role': 'reviewer', 'uid': 883,
                'evaluation_intent_sha256': case.intent_sha256, 'absent_members': []}}
            control = {'control_identity': host.asdict(owner)}
            native = {'authority_installation_sha256': '1' * 64}
            with patch.object(host, 'read_foo_historical_review_packet',
                              return_value=(packet, request, control, native)), \
                 patch.object(host, 'historical_review_packet_root', return_value=case.root), \
                 patch.object(host, '_retain_handoff_original', retained), \
                 patch.object(host.os, 'getuid', return_value=883), \
                 patch.object(host.os, 'geteuid', return_value=883):
                binding = host._historical_binding(material, 'e' * 64)
                observed = binding.observe_first_guarded(review, case.intent_sha256)
                self.assertIsNotNone(observed)
                eligibility = binding.reserve_first_guarded(observed)
            self.assertEqual(eligibility.original_id, case.review_original)
            self.assertEqual(eligibility.intent_sha256, case.intent_sha256)
            self.assertIsNone(binding.reserve_first_guarded(
                replace(observed, intent_sha256='0' * 64)))
        self.assertEqual(retained.call_count, 2)

    def test_nested_packet_rejects_an_unsafe_common_sealed_root(self):
        nested = host._HISTORICAL_CASES[1].root / 'first-guarded-unstarted.json'
        safe = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0)
        unsafe = SimpleNamespace(st_mode=stat.S_IFDIR | 0o775, st_uid=0)
        def lstat(path):
            return unsafe if path == host._HISTORICAL_ROOT else safe
        with patch.object(Path, 'lstat', autospec=True, side_effect=lstat):
            with self.assertRaisesRegex(Hold, 'historical_custody'):
                host._sealed_json(nested)

    def test_fixed_factory_uses_only_pinned_controller_endpoint(self):
        class StubStock:
            def __init__(self, **kwargs): pass
        with patch.object(host, 'protected_record', return_value=self.data), \
             patch.object(host, '_assert_auth_reference'), \
             patch.object(host, 'StockCodexBinding', StubStock), \
             patch.object(host, 'bind_controller_review_guard_client', return_value=(Mock(), Mock(), Mock())) as bridge, \
             patch.object(host.os, 'getuid', return_value=883), \
             patch.object(host.os, 'geteuid', return_value=883), \
             patch.dict(os.environ, {host._PIN_ENV:digest(self.data)}, clear=False):
            _, sources = host.load_reviewer_host_binding(assembly=self.assembly)
        self.assertIsInstance(sources.host_runner._broker, host.ReviewerGuardBroker)
        self.assertEqual(bridge.call_args.kwargs['endpoint'].path, Path('/run/uif/review-guard.sock'))
        self.assertEqual(bridge.call_args.kwargs['control_uid'], 879)
        self.assertNotEqual(bridge.call_args.kwargs['control_uid'], self.data['control_uid'])

    def test_historical_recovery_uses_only_its_fixed_socket_tree_and_packet(self):
        class StubStock:
            def __init__(self, **kwargs): pass
        packet = object()
        data = {
            **self.data,
            'native_completion_endpoint': {
                'path': '/run/uif-1353-review-recovery/native/review-read.sock',
                'uid': 1000,
            },
            'controller_guard_endpoint': {
                'path': '/run/uif-1353-review-recovery/controller/review-guard.sock',
                'uid': 879,
            },
            'historical_first_guarded_sha256': 'f' * 64,
        }
        root = host._RECOVERY_ROOT
        assembly = EnrolledAssembly(
            'reviewer', 883, 883, '1' * 64, '2' * 64,
            (
                ('review', OwnerEndpoint(root / 'reviewer/review.sock', 883)),
                ('terminal-receipt', OwnerEndpoint(root / 'reviewer/terminal-receipt.sock', 883)),
                ('verdict-read', OwnerEndpoint(root / 'reviewer/verdict-read.sock', 883)),
            ),
            'uif.ordinary-role-assembly/3',
            (('review', 1000), ('terminal-receipt', 883), ('verdict-read', 983)),
        )
        recovery = object()
        with patch.object(host, 'protected_record', return_value=data), \
             patch.object(host, '_assert_auth_reference'), \
             patch.object(host, 'StockCodexBinding', StubStock), \
             patch.object(host, 'read_foo_historical_review_packet', return_value=packet) as read_packet, \
             patch.object(host, '_historical_binding', return_value=recovery), \
             patch.object(host.os, 'getuid', return_value=883), \
             patch.object(host.os, 'geteuid', return_value=883), \
             patch.dict(os.environ, {host._RECOVERY_PIN_ENV: digest(data)}, clear=False):
            _, sources = host.load_historical_recovery_reviewer_host_binding(
                assembly=assembly, broker=self.broker)
        read_packet.assert_called_once_with('f' * 64)
        self.assertIs(sources.first_guarded_recovery, recovery)

    def test_historical_recovery_refuses_a_standard_reviewer_socket(self):
        data = {**self.data, 'historical_first_guarded_sha256': 'f' * 64}
        with patch.object(host, 'protected_record', return_value=data), \
             patch.object(host, '_assert_auth_reference'), \
             patch.object(host, 'StockCodexBinding'), \
             patch.object(host.os, 'getuid', return_value=883), \
             patch.object(host.os, 'geteuid', return_value=883), \
             patch.dict(os.environ, {host._RECOVERY_PIN_ENV: digest(data)}, clear=False):
            with self.assertRaisesRegex(Hold, 'historical_recovery_endpoints'):
                host.load_historical_recovery_reviewer_host_binding(
                    assembly=self.assembly, broker=self.broker)

    def test_protected_slot_path_is_checked_even_before_the_helper_creates_it(self):
        case = fixtures.OrdinaryReviewEvidenceTest()
        case.setUp()
        request = ReviewEvaluationRequest('1' * 64, '2' * 64, case.signal, case.reviewer, '3' * 64)
        launch = host.GuardedNoWriteLaunch(request, '4' * 64, 'lease123', '5' * 64)
        self.broker.resolve_launch.return_value = launch
        slot = digest({'schema': 'uif-role-slot/2', 'lease_id': launch.lease_id})
        raw = {'launch_sha256': launch.launch_sha256}
        prepared = host.PreparedGuardedEvaluation(request, 883, '6' * 64, '7' * 64, '8' * 64,
            launch.role_policy_sha256, str(host._REVIEW_ROOT / slot / 'workspaces' / 'UIF-1'),
            str(host._REVIEW_ROOT / slot / 'attempts' / f'review-UIF-1-{slot[:16]}'), raw, digest(raw))
        self.assertTrue(host._prepared_scope(self.broker, request, prepared))
        self.assertFalse(host._prepared_scope(self.broker, request, replace(prepared,
            directory=str(host._REVIEW_ROOT / slot / 'attempts' / f'review-UIF-2-{slot[:16]}'))))

    def test_live_decision_is_held_until_guard_projection_then_authored(self):
        stock = object.__new__(StockCodexBinding)
        stock.dispatch_reviewer_decision = AsyncMock()
        broker = host.ReviewerGuardBroker(
            Mock(), Mock(), Mock(), Mock(), Mock(return_value=True),
            Mock(return_value={'runner':'pinned'}), Mock(return_value='review current exact run'),
            Mock(return_value=True),
            Mock(return_value={'accepted': True, 'thread_id': 'thread-1', 'turn_id': 'turn-1'}),
            Mock(return_value=None), Mock(return_value=object()),
            Mock(return_value=object()))
        runner = host.ReviewerStockCodexRunner(stock, broker)
        author = Mock()
        runner.install_decision_callback(author)
        resource = Mock(return_value=True)
        runner.run(workspace=Path('/private/workspace'), directory=Path('/private/attempt'),
                   request={'guard':'owned'}, mode='read-only', stop=lambda: False,
                   resource_check=resource, model='approved-model', effort='medium')
        broker.wait_for_terminal_projection.assert_called_once()
        author.assert_called_once_with(broker.build_decision.return_value)

    def test_missing_projection_never_authors_live_turn_result(self):
        stock = object.__new__(StockCodexBinding)
        stock.dispatch_reviewer_decision = AsyncMock()
        broker = host.ReviewerGuardBroker(
            Mock(), Mock(), Mock(), Mock(), Mock(return_value=True), Mock(return_value={}),
            Mock(return_value='review'), Mock(return_value=True),
            Mock(return_value={'accepted': False, 'thread_id': 'thread-1', 'turn_id': 'turn-1'}),
            Mock(return_value=None), Mock(return_value=None), Mock())
        runner = host.ReviewerStockCodexRunner(stock, broker)
        author = Mock(); runner.install_decision_callback(author)
        with self.assertRaisesRegex(Hold, 'stock_projection'):
            runner.run(workspace=Path('/private/workspace'), directory=Path('/private/attempt'),
                       request={'guard':'owned'}, mode='read-only', stop=lambda: False,
                       resource_check=lambda: True, model='approved-model', effort='medium')
        author.assert_not_called()

    def test_fixed_runner_joins_its_sealed_runner_request_to_the_guarded_terminal(self):
        case = fixtures.OrdinaryReviewEvidenceTest()
        case.setUp()
        request = ReviewEvaluationRequest('1'*64, '2'*64, case.signal, case.reviewer, '3'*64)
        launch = host.GuardedNoWriteLaunch(request, '4'*64, 'lease123', '5'*64)
        runner_request = {'launch_sha256': launch.launch_sha256, 'lease_id': launch.lease_id,
                          'role_policy_sha256': launch.role_policy_sha256}
        prepared = host.PreparedGuardedEvaluation(request, 883, '6'*64, '7'*64, '8'*64,
            launch.role_policy_sha256, '/private/workspace', '/private/attempt',
            runner_request, digest(runner_request))
        proof = SimpleNamespace(launch=launch, returned_projection_sha256='a'*64,
            stopped=SimpleNamespace(evaluator_session='thread-1', terminal_sha256='b'*64,
                                    outputs_sha256='c'*64))
        custody = host.ReviewCustody(Path('/private/reviewer'), case.reviewer, 883, 1000)
        material = host.FooReviewerMaterial('d'*64, 'e'*64, custody, '3'*64, 983,
            ('UIF', 'OffMenu'), OwnerEndpoint(Path('/run/uif/review-read.sock'), 1000))
        endpoint = OwnerEndpoint(Path('/run/uif/review-guard.sock'), 879)
        start = Mock()
        with patch.object(host, 'bind_controller_review_guard_client',
                return_value=(Mock(return_value=prepared), Mock(return_value=proof), start)), \
             patch.object(host, 'read_guarded_review_decision',
                return_value={'accepted': True, 'thread_id': 'thread-1', 'turn_id': 'turn-1'}):
            broker = host._fixed_broker(material, endpoint, {})
            broker.prepare_guarded(request)
            runner = host.ReviewerStockCodexRunner(object.__new__(StockCodexBinding), broker)
            author = Mock()
            runner.install_decision_callback(author)
            runner.run(workspace=Path(prepared.workspace), directory=Path(prepared.directory),
                       request=runner_request, mode='read-only', stop=lambda: False,
                       resource_check=lambda: True, model='approved-model', effort='medium')
        start.assert_called_once_with(request)
        decision = author.call_args.args[0]
        self.assertEqual((decision.original_id, decision.run_id, decision.accepted),
                         (request.original_id, launch.run_id, True))

    def test_fixed_broker_accepts_the_live_two_argument_evaluator_port_once(self):
        """The evaluator supplies its authenticated current result on submit.

        This exercises the production composition boundary: the adapter must
        not turn the two-argument guarded-evaluator port into the historical
        one-argument helper, and a repeated read must return the same guarded
        preparation rather than make another reservation.
        """
        case = fixtures.OrdinaryReviewEvidenceTest(); case.setUp()
        request = ReviewEvaluationRequest('1' * 64, '2' * 64, case.signal,
                                         case.reviewer, '3' * 64)
        launch = host.GuardedNoWriteLaunch(request, '4' * 64, 'lease123', '5' * 64)
        runner_request = {'launch_sha256': launch.launch_sha256, 'lease_id': launch.lease_id,
                          'role_policy_sha256': launch.role_policy_sha256}
        prepared = host.PreparedGuardedEvaluation(request, 883, '6' * 64, '7' * 64, '8' * 64,
            launch.role_policy_sha256, '/private/workspace', '/private/attempt',
            runner_request, digest(runner_request))
        custody = host.ReviewCustody(Path('/private/reviewer'), case.reviewer, 883, 1000)
        material = host.FooReviewerMaterial('d' * 64, 'e' * 64, custody, '3' * 64, 983,
            ('UIF', 'OffMenu'), OwnerEndpoint(Path('/run/uif/review-read.sock'), 1000))
        endpoint = OwnerEndpoint(Path('/run/uif/review-guard.sock'), 879)
        prepare = Mock(return_value=prepared)
        current = object()
        with patch.object(host, 'bind_controller_review_guard_client',
                return_value=(prepare, Mock(), Mock())):
            broker = host._fixed_broker(material, endpoint, {})
            self.assertIs(broker.prepare_guarded(request, current), prepared)
            self.assertIs(broker.prepare_guarded(request, object()), prepared)
        prepare.assert_called_once_with(request, current)
