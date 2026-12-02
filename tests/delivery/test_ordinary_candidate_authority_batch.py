from dataclasses import asdict, replace
from unittest.mock import Mock
import unittest

from uif.effect_authority import Scope, SourcePin
from uif.handoff_store import Hold
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_candidate_authority_batch import (
    InstalledProjectBinding, OrdinaryCandidateAuthorityBatch, RawOrdinaryCandidateExpectation,
)
from uif.stokowski_cloudflare.remote_authority import AccessTransport
from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable


class OrdinaryCandidateAuthorityBatchTest(unittest.TestCase):
    def setUp(self):
        self.transport = AccessTransport.__new__(AccessTransport)
        self.transport.request = Mock()
        self.installation = 'a' * 64
        self.epoch = 7
        self.client = OrdinaryCandidateAuthorityBatch(self.transport,
            installation_sha256=self.installation, coordinator_epoch=self.epoch)

    def candidate(self, number=1):
        issue = f'{number:08x}-1111-2222-3333-444444444444'
        source = SourcePin('maldous/uif', 'develop', 'a' * 40, 'b' * 40, 'c' * 40)
        return RawOrdinaryCandidateExpectation(OrdinaryAdmissionCandidate('UIF', issue, 'd' * 64), source,
            InstalledProjectBinding('repository-uif', '11111111-1111-1111-1111-111111111111',
                                    '22222222-2222-2222-2222-222222222222'))

    def scope(self, item):
        binding = item.installed_binding
        return Scope(binding.repository_id, LinearKey(binding.workspace_id, binding.project_id, item.hint.issue_id))

    def reply(self, expectations, *, stopped=False):
        return {'installation_sha256': self.installation, 'coordinator_epoch': self.epoch,
                'stopped': stopped, 'candidates': [
                    {'project': item.hint.project, 'issue_id': item.hint.issue_id,
                     'source': asdict(item.source), 'scope': asdict(self.scope(item)),
                     'disposition': 'unclaimed'} for item in expectations]}

    def test_one_call_for_a_bounded_exact_slice(self):
        items = tuple(self.candidate(i) for i in range(1, 17))
        self.transport.request.return_value = self.reply(items)
        observed = self.client.read_raw(items)
        self.assertEqual([item.disposition for item in observed], ['unclaimed'] * 16)
        self.transport.request.assert_called_once_with('/v1/candidate/read', {
            'installation_sha256': self.installation, 'expected_coordinator_epoch': self.epoch,
            'candidates': [{'project': item.hint.project, 'issue_id': item.hint.issue_id,
                            'source': asdict(item.source)} for item in items],
        })

    def test_empty_large_duplicate_and_invalid_type_are_refused_before_send(self):
        duplicate = self.candidate()
        duplicate_with_changed_source = replace(duplicate, source=replace(duplicate.source, head='f' * 40))
        for items, reason in (((), 'bounds'),
                              (tuple(self.candidate(i) for i in range(1, 18)), 'bounds'),
                              ((duplicate, duplicate_with_changed_source), 'duplicate'),
                              (('invalid',), 'expectation')):
            with self.subTest(reason=reason), self.assertRaisesRegex(Hold, reason):
                self.client.read_raw(items)
        self.transport.request.assert_not_called()

    def test_unavailable_transport_remains_a_hold(self):
        self.transport.request.side_effect = AuthorityUnavailable('authority_transport_outcome_unknown')
        with self.assertRaisesRegex(AuthorityUnavailable, 'outcome_unknown'):
            self.client.read_raw((self.candidate(),))

    def test_installation_epoch_stopped_and_claim_drift_hold(self):
        item = self.candidate()
        cases = []
        changed = self.reply((item,)); changed['installation_sha256'] = 'b' * 64; cases.append(changed)
        changed = self.reply((item,)); changed['coordinator_epoch'] = self.epoch + 1; cases.append(changed)
        cases.append(self.reply((item,), stopped=True))
        changed = self.reply((item,)); changed['candidates'][0]['disposition'] = 'owned'; cases.append(changed)
        changed = self.reply((item,)); changed['candidates'][0]['scope']['repository_id'] = 'foreign'; cases.append(changed)
        for reply in cases:
            with self.subTest(reply=reply), self.assertRaises(Hold):
                self.transport.request.return_value = reply
                self.client.read_raw((item,))

    def test_reordered_or_wrong_source_reply_holds(self):
        first, second = self.candidate(1), self.candidate(2)
        reply = self.reply((first, second))
        reply['candidates'].reverse()
        self.transport.request.return_value = reply
        with self.assertRaisesRegex(Hold, 'changed'):
            self.client.read_raw((first, second))
        reply = self.reply((first,))
        reply['candidates'][0]['source']['tree'] = 'f' * 40
        self.transport.request.return_value = reply
        with self.assertRaisesRegex(Hold, 'changed'):
            self.client.read_raw((first,))

    def test_raw_mode_needs_no_prior_scope_and_returns_a_checked_scope(self):
        candidate = self.candidate()
        raw = replace(candidate, installed_binding=None)
        self.transport.request.return_value = self.reply((candidate,))
        observed, = self.client.read_raw((raw,))
        self.assertEqual((observed.scope, observed.disposition), (self.scope(candidate), 'unclaimed'))
        self.transport.request.assert_called_once()

    def test_raw_mode_rejects_foreign_installed_binding_and_source(self):
        raw = self.candidate()
        reply = self.reply((raw,))
        reply['candidates'][0]['scope']['key']['project_id'] = '99999999-9999-9999-9999-999999999999'
        self.transport.request.return_value = reply
        with self.assertRaisesRegex(Hold, 'binding_changed'):
            self.client.read_raw((raw,))
        reply = self.reply((raw,))
        reply['candidates'][0]['source']['head'] = 'f' * 40
        self.transport.request.return_value = reply
        with self.assertRaisesRegex(Hold, 'raw_reply_changed'):
            self.client.read_raw((raw,))
