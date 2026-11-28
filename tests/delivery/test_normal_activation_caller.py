from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Lock
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold, wire
from uif.stokowski_cloudflare import normal_activation_caller as module
from uif.stokowski_cloudflare.normal_activation_caller import FixedNormalActivationCaller
from uif.stokowski_cloudflare.remote_authority import AccessTransport, AuthorityUnavailable
from uif.stokowski_cloudflare.startup_control_original import NormalActivationOriginal, UNIT


class NormalActivationCallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory())
        self.directory = Path(self.temp) / 'existing-owner-original'
        self.directory.mkdir(mode=0o700)
        self.control = AuthorityIdentity('authority', 'a'*64, 'b'*64, 'control-session')
        self.native = replace(self.control, session_id='native-session')
        self.installation = 'c'*64
        self.facts = {'installation': {
            'status': 'normal_pair_committed_on_disk', 'operation_id': '1'*64,
            'release_sha256': '2'*64, 'staging_receipt_sha256': '3'*64,
            'selection_receipt_sha256': '4'*64,
            'manager_status': 'effective_normal_stopped_same_original_observation',
            'installation_accepted': False, 'native_startup_verified': False},
            'manager': {'status': 'effective_normal_stopped_same_original_observation',
                        'unit': UNIT, 'installation_accepted': False, 'native_startup_verified': False}}
        self.evidence = wire(self.facts)
        self.original = NormalActivationOriginal('normal-original', 4, 'uif1313-normal-installed',
            self.native.session_id, sha256(self.evidence).hexdigest(), 5, 'prior-original')
        self.status = dict(asdict(self.control), role='control', installation_sha256=self.installation,
                           commissioned_sha256=self.installation, coordinator_epoch=4,
                           stopped=True, normal_startup_request_id='prior-original')
        self.ack = dict(stopped=False, coordinator_epoch=5, expected_coordinator_epoch=4,
                        startup=dict(self.original.body()['startup'], unit=UNIT))
        self.port = AccessTransport('https://existing-owner.invalid', '/unused-owner-credential')
        self.port.request = Mock(side_effect=self.reply)
        self.resolver = Mock(side_effect=lambda: (self.original, self.evidence, True))
        self.caller = FixedNormalActivationCaller(self.port, control_identity=self.control,
            native_identity=self.native, installation_sha256=self.installation,
            original_directory=self.directory, resolve_verified_installation=self.resolver)

    def reply(self, path, data=None):
        if path == '/v1/status':
            return self.status
        if path == '/v1/control':
            self.assertTrue((self.directory / module._ORIGINAL).is_file())
            self.assertEqual(data, self.original.body())
            return self.ack
        self.assertEqual(path, '/v1/transition/original')
        self.assertEqual(data, dict(installation_sha256=self.installation,
            session_id=self.control.session_id, request_id='normal-original'))
        return self.ack

    def paths(self):
        return [call.args[0] for call in self.port.request.call_args_list]

    def test_reserves_exact_original_then_only_reads_it_even_when_requested_release_changes(self):
        result = self.caller()
        self.assertEqual(result['status'], 'original_acknowledged')
        self.assertFalse(result['native_startup_verified'])
        self.original = replace(self.original, request_id='different', stage='uif1313-normal-new')
        self.resolver.side_effect = AssertionError('mutable host evidence must not reopen send')
        self.assertEqual(self.caller(), result)
        self.assertEqual(self.paths(), ['/v1/status','/v1/control','/v1/transition/original'])
        self.resolver.assert_called_once()

    def test_status_pins_and_stopped_epoch_preconditions_refuse_before_reservation(self):
        for key, changed in [('role','native'),('session_id','other-control'),('authority_id','other'),
            ('deployment_sha256','d'*64),('policy_sha256','d'*64),('installation_sha256','d'*64),
            ('commissioned_sha256','d'*64),('coordinator_epoch',5),('coordinator_epoch',True),
            ('stopped',False),('stopped',1),('normal_startup_request_id','other')]:
            with self.subTest(key=key, changed=changed):
                original = self.status.copy()
                self.status[key] = changed
                with self.assertRaisesRegex(Hold,'normal_control_status_changed'):
                    self.caller()
                self.status = original
                self.assertFalse((self.directory / module._ORIGINAL).exists())
        self.assertEqual(set(self.paths()), {'/v1/status'})

    def test_unstopped_current_epoch_does_not_invent_an_epoch_increment(self):
        self.status['stopped'] = False
        self.resolver.side_effect = lambda: (self.original, self.evidence, False)
        with self.assertRaisesRegex(Hold,'normal_control_status_changed'):
            self.caller()
        self.original = replace(self.original,startup_epoch=4)
        self.ack = dict(self.ack,coordinator_epoch=4,startup=dict(self.original.body()['startup'],unit=UNIT))
        self.assertEqual(self.caller()['coordinator_epoch'],4)

    def test_actual_factual_inputs_and_native_binding_are_required(self):
        for field, value in [('status','not-installed'),('native_startup_verified',True),
                             ('manager_status','unknown-output')]:
            original = self.facts['installation'].copy()
            self.facts['installation'][field] = value
            self.evidence = wire(self.facts)
            self.original = replace(self.original,evidence_sha256=sha256(self.evidence).hexdigest())
            with self.assertRaisesRegex(Hold,'normal_control_installation_evidence'):
                self.caller()
            self.facts['installation'] = original
        self.evidence = wire(self.facts)
        self.original = replace(self.original,evidence_sha256='e'*64)
        with self.assertRaisesRegex(Hold,'normal_control_installation_evidence'):
            self.caller()
        self.original = replace(self.original,evidence_sha256=sha256(self.evidence).hexdigest(),session_id='other-native')
        with self.assertRaisesRegex(Hold,'normal_control_installation_evidence'):
            self.caller()
        self.port.request.assert_not_called()

    def test_initial_disk_manager_observation_does_not_replace_independent_current_readback(self):
        self.facts['installation']['manager_status'] = 'disk_matches_manager_reload_needed'
        self.evidence = wire(self.facts)
        self.original = replace(self.original,evidence_sha256=sha256(self.evidence).hexdigest())
        self.ack = dict(self.ack,startup=dict(self.original.body()['startup'],unit=UNIT))
        self.assertEqual(self.caller()['status'],'original_acknowledged')

    def test_lost_response_observes_same_original_and_never_retries_write(self):
        self.port.request.side_effect = [self.status, AuthorityUnavailable('lost'), self.ack, self.ack]
        self.assertEqual(self.caller()['status'],'original_acknowledged')
        self.assertEqual(self.caller()['status'],'original_acknowledged')
        self.assertEqual(self.paths(), ['/v1/status','/v1/control','/v1/transition/original','/v1/transition/original'])

    def test_unknown_and_deterministic_failure_remain_original_only(self):
        for failure in [AuthorityUnavailable('lost'), Hold('authority_http_403')]:
            with self.subTest(failure=failure):
                directory = self.directory / str(type(failure).__name__)
                directory.mkdir(mode=0o700)
                caller = FixedNormalActivationCaller(self.port,control_identity=self.control,native_identity=self.native,
                    installation_sha256=self.installation,original_directory=directory,resolve_verified_installation=self.resolver)
                self.port.request.reset_mock()
                self.port.request.side_effect = [self.status,failure,None,None]
                with self.assertRaises(Hold):
                    caller()
                with self.assertRaises(Hold):
                    caller()
                self.assertEqual(self.paths().count('/v1/control'),1)
                self.assertEqual(self.paths()[-1],'/v1/transition/original')

    def test_crash_after_durable_reservation_before_send_only_observes(self):
        publish = module._publish_private_original
        def interrupted(*args, **kwargs):
            publish(*args, **kwargs)
            raise OSError('lost durability acknowledgement')
        with patch.object(module,'_publish_private_original',side_effect=interrupted):
            with self.assertRaises(OSError):
                self.caller()
        self.assertEqual(self.paths(), ['/v1/status'])
        self.port.request.side_effect = lambda path, data=None: None
        with self.assertRaisesRegex(Hold,'startup_original_acknowledgement_unverified'):
            self.caller()
        self.assertEqual(self.paths(), ['/v1/status','/v1/transition/original'])

    def test_retained_record_custody_and_identity_changes_refuse_without_network(self):
        self.caller()
        self.port.request.reset_mock()
        record = self.directory / module._ORIGINAL
        record.chmod(0o644)
        with self.assertRaisesRegex(Hold,'authority_handoff_receipt_custody'):
            self.caller()
        record.chmod(0o600)
        self.caller._installation = 'd'*64
        with self.assertRaisesRegex(Hold,'normal_control_retained_original'):
            self.caller()
        self.port.request.assert_not_called()

    def test_concurrent_invocations_reserve_one_original_and_send_once(self):
        barrier, lock, sent = Barrier(2), Lock(), []
        def reply(path,data=None):
            if path == '/v1/status':
                barrier.wait(timeout=5)
                return self.status
            if path == '/v1/control':
                with lock:
                    sent.append(data)
                return self.ack
            with lock:
                if not sent:
                    raise AuthorityUnavailable('original not yet visible')
            return self.ack
        self.port.request.side_effect = reply
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.caller) for _ in range(2)]
            outcomes = []
            for future in futures:
                try:
                    outcomes.append(future.result(timeout=10))
                except AuthorityUnavailable:
                    outcomes.append(None)
        self.assertEqual(len(sent),1)
        self.assertEqual(sent[0],self.original.body())
        self.assertTrue(any(outcomes))
        self.assertEqual(self.paths().count('/v1/control'),1)


if __name__ == '__main__':
    unittest.main()
