from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import os
import unittest
from unittest.mock import Mock, patch

from foo_assess_settlement_pins import (
    AssessSettlementPins, NativeRetainedAssess, ATTEST, SCHEMA,
    _alias, _digest, _primary, _release, _wire, sha256,
)


class AssessPinTests(unittest.TestCase):
    def setUp(self):
        holder = TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name)
        self.native = Mock()
        self.claim = Mock()
        self.no_write = Mock(return_value={'no_write': True})
        self.realm = '9'*64
        self.pins = AssessSettlementPins(self.root, native_uid=1000, control_uid=983,
            native_session='native', control_session='control', realm=self.realm,
            read_retained_native=self.native, clock=lambda: 100)
        # The module is exercised as an ordinary CI user with real atomic
        # writes, but without pretending this local folder is system custody.
        directory = patch.object(self.pins, '_open', side_effect=lambda: os.open(self.root, os.O_DIRECTORY))
        directory.start()
        self.addCleanup(directory.stop)
        actual = os.fstat
        def fixture_stat(fd):
            original = actual(fd)
            fields = {name: getattr(original, name) for name in dir(original) if name.startswith('st_')}
            fields['st_uid'] = 0
            return SimpleNamespace(**fields)
        fixture_mode = patch('foo_assess_settlement_pins.os.fstat', side_effect=fixture_stat)
        fixture_mode.start()
        self.addCleanup(fixture_mode.stop)
        self.packet = self.build('assess-a', 'lease-a', 'text result')

    def build(self, attempt, lease_id, result):
        fence = {'owner_session': 'native', 'lease_id': lease_id,
                 'scope': {'repository_id': '1447590493', 'key': {
                     'issue_id': 'a9c88e27-ba70-4e68-90cf-9353f808e352',
                     'project_id': 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'}},
                 'source': {'repository': 'maldous/uif', 'branch': 'develop'}}
        intent = {'role': 'assess', 'invocation': 'turn-id'}
        fields = {'fence': fence, 'attempt_id': attempt, 'run': 1,
                  'intent_sha256': _digest(intent), 'result_sha256': sha256(result.encode()).hexdigest()}
        request = {**fields, 'claim_request_id': '1'*64, 'grant_sha256': '2'*64}
        request['request_id'] = _digest({'schema': 'uif.assess-only-attestation/1', **request})
        completion = {'fence': fence, 'accepted': True,
                      'receipt_sha256': _digest({'schema': 'uif.assess-only-no-write-completion/1',
                                                 **fields, 'report': {'kind': 'suppressed'}})}
        lease = {'fence': fence, 'expires_at': 105}
        raw = _wire({'schema': 'uif.assess-only-result/1', 'control_request': request,
                     'intent': intent, 'provider_receipt': dict(intent, session_id='provider/receipt'),
                     'result_text': result})
        self.native.return_value = NativeRetainedAssess(raw, sha256(raw).hexdigest(), lease)
        self.claim.return_value = {'project': 'UIF', 'attempt_id': attempt, 'lease': lease}
        return {'schema': SCHEMA, 'lease': lease, 'completion': completion,
                'attestation': request, 'attestation_sha256': _digest(request)}

    def prepare(self, packet=None):
        return self.pins.prepare(_wire(packet or self.packet), uid=983, session='control')

    def publish(self, packet=None):
        return self.pins.publish(self.prepare(packet), observe_claim=self.claim, observe_no_write=self.no_write)

    def test_exact_control_original_and_independent_native_lookups(self):
        packet = self.packet
        self.assertEqual(self.publish(), {'attestation_sha256': packet['attestation_sha256']})
        req = packet['attestation']
        self.native.assert_called_once_with(req['attempt_id'], req['claim_request_id'])
        self.claim.assert_called_once_with({'project': 'UIF', 'by_attempt': True, 'identifier': req['attempt_id']})
        self.assertEqual(self.pins.lookup(ATTEST, 983, _wire(req), 'control'), packet)
        self.assertEqual(self.pins.lookup('/v1/completion/read', 1000, _wire({'current': packet['lease']}),
                                          'native'), packet)
        check = {'installation_sha256': self.realm, 'session_id': 'control', 'request_id': req['request_id']}
        self.assertEqual(self.pins.lookup('/v1/transition/original', 983, _wire(check), 'control'), packet)
        release = {'request_id': _release(packet), 'completion': packet['completion']}
        self.assertEqual(self.pins.lookup('/v1/release', 1000, _wire(release), 'native'), packet)
        self.assertIsNone(self.pins.lookup('/v1/release', 983, _wire(release), 'control'))
        self.assertIsNone(self.pins.lookup(ATTEST, 1000, _wire(req), 'native'))
        self.assertIsNone(self.pins.lookup(ATTEST, 983, _wire(req), 'different-control'))
        self.assertEqual(self.publish(), {'attestation_sha256': packet['attestation_sha256']})
        self.native.assert_called_once()
        self.claim.assert_called_once()

    def test_failed_original_is_independently_validated_and_pinned(self):
        packet = self.packet
        request = packet['attestation']
        intent = {'role': 'assess', 'invocation': 'turn-id', 'model': 'gpt-6-luna',
                  'client': 'responses', 'selected_route': {'model': 'gpt-6-luna',
                  'client': 'responses', 'provider': 'openai-responses-capped'}}
        failure = {'provider': 'openai-responses-capped', 'operation': 'turn-id',
                   'model': 'gpt-6-luna', 'attempt_key': '3'*64, 'original': '4'*64,
                   'response_sha256': '5'*64, 'http_status': 500, 'reason': 'http-error'}

        def bind():
            request.pop('request_id', None)
            request.update(disposition='provider-terminal-failure',
                           intent_sha256=_digest(intent), result_sha256=_digest(failure))
            request['request_id'] = _digest({'schema': 'uif.assess-only-failure-attestation/1', **request})
            fields = {key: request[key] for key in (
                'fence', 'attempt_id', 'run', 'intent_sha256', 'result_sha256', 'disposition')}
            packet['completion']['receipt_sha256'] = _digest({
                'schema': 'uif.assess-only-no-write-failure-completion/1',
                **fields, 'report': {'kind': 'suppressed'}})
            packet['attestation_sha256'] = _digest(request)
            raw = _wire({'schema': 'uif.assess-only-failed-original/1', 'control_request': request,
                         'intent': intent, 'failure': failure})
            self.native.return_value = NativeRetainedAssess(raw, sha256(raw).hexdigest(), packet['lease'])

        failure['model'] = 'different'
        bind()
        with self.assertRaises(ValueError):
            self.prepare()
        failure['model'] = intent['model']
        failure['http_status'] = 202
        bind()
        with self.assertRaises(ValueError):
            self.prepare()
        failure['http_status'] = 500
        bind()
        self.publish()
        self.assertEqual(self.pins.lookup(ATTEST, 983, _wire(request), 'control'), packet)
        completion = packet['completion']
        self.assertEqual(self.pins.lookup('/v1/release', 1000,
            _wire({'request_id': _release(packet), 'completion': completion}), 'native'), packet)

    def test_requires_genuine_native_claim_and_no_write(self):
        prepared = self.prepare()
        expected = self.claim.return_value
        self.claim.return_value = {**expected, 'attempt_id': 'different-attempt'}
        with self.assertRaises(ValueError):
            self.pins.publish(prepared, observe_claim=self.claim, observe_no_write=self.no_write)
        self.no_write.assert_not_called()
        self.claim.return_value = expected
        self.no_write.return_value = {'no_write': 1}
        with self.assertRaises(ValueError):
            self.pins.publish(prepared, observe_claim=self.claim, observe_no_write=self.no_write)
        self.assertFalse(tuple(self.root.iterdir()))

    def test_untrusted_control_or_changed_retained_output_prevents_publish(self):
        with self.assertRaises(ValueError):
            self.pins.prepare(_wire(self.packet), uid=1000, session='native')
        self.native.assert_not_called()
        original = self.native.return_value
        self.native.return_value = NativeRetainedAssess(original.raw + b' ', original.original_sha256, original.lease)
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(tuple(self.root.iterdir()))

    def test_multiple_originals_and_no_alias_without_primary(self):
        old = self.packet
        self.publish()
        new = self.build('assess-b', 'lease-b', 'different independently retained bytes')
        self.publish(new)
        self.assertEqual(self.pins.lookup(ATTEST, 983, _wire(old['attestation']), 'control'), old)
        self.assertEqual(self.pins.lookup(ATTEST, 983, _wire(new['attestation']), 'control'), new)
        req = new['attestation']
        key = self.root / _alias(req['request_id'])
        self.assertTrue(key.exists())
        (self.root / _primary(req['fence'])).unlink()
        check = {'installation_sha256': self.realm, 'session_id': 'control', 'request_id': req['request_id']}
        self.assertIsNone(self.pins.lookup('/v1/transition/original', 983, _wire(check), 'control'))
        self.assertIsNotNone(self.pins.lookup(ATTEST, 983, _wire(old['attestation']), 'control'))

    def test_conflicting_original_never_replaces_existing_pin(self):
        existing = self.packet
        self.publish()
        conflicting = self.build('assess-a', 'lease-a', 'conflicting text')
        with self.assertRaises(ValueError):
            self.prepare(conflicting)
        self.assertEqual(self.pins.lookup(ATTEST, 983, _wire(existing['attestation']), 'control'), existing)
        self.assertIsNone(self.pins.lookup(ATTEST, 983, _wire(conflicting['attestation']), 'control'))
