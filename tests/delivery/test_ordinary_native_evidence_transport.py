"""Bounded raw-candidate evidence wire tests; no listener or host effects."""
import socket
import json
from hashlib import sha256
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from uif.effect_authority import Scope, SourcePin
from uif.handoff_store import Hold, decode
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_candidate_authority_batch import (
    InstalledProjectBinding,
)
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinaryIssue
from uif.stokowski_cloudflare import ordinary_native_evidence_transport as transport


class NativeEvidenceBatchWireTest(unittest.TestCase):
    release = 'a' * 64

    def expectation(self, number):
        issue = f'00000000-0000-4000-8000-{number:012d}'
        hint = OrdinaryAdmissionCandidate('UIF', issue, f'{number:064x}')
        source = SourcePin('maldous/uif', 'develop', 'b' * 40, 'c' * 40, 'd' * 40)
        binding = InstalledProjectBinding('repository-uif',
            '11111111-1111-4111-8111-111111111111',
            '22222222-2222-4222-8222-222222222222')
        return transport.RawOrdinaryCandidateExpectation(hint, source, binding)

    def current(self, expectation):
        scope = Scope(expectation.installed_binding.repository_id, LinearKey(
            expectation.installed_binding.workspace_id, expectation.installed_binding.project_id,
            expectation.hint.issue_id))
        return CurrentOrdinaryIssue(expectation.hint.project, scope,
            'UIF-1', expectation.hint.scope_sha256, True, 'claim_absent', 2, 'e' * 64)

    def test_batch_request_is_bounded_ordered_and_exact(self):
        expectations = tuple(self.expectation(i) for i in (1, 2))
        raw = transport._request(self.release, 'candidates', expectations)
        body = decode(raw, limit=32768)
        self.assertEqual(body['kind'], 'candidates')
        self.assertEqual(transport._candidate_expectations(body['expectations'], self.release), expectations)
        with self.assertRaisesRegex(Hold, 'candidates'):
            transport._request(self.release, 'candidates', expectations * 9)
        with self.assertRaisesRegex(Hold, 'candidates'):
            transport._request(self.release, 'candidates', (expectations[0], expectations[0]))

    def test_per_item_current_or_hold_reply_is_exact_and_order_preserving(self):
        first, second = (self.expectation(i) for i in (1, 2))
        results = (
            transport.RawOrdinaryCandidateResult(first, self.current(first), None),
            transport.RawOrdinaryCandidateResult(second, None, 'native_tracker_unavailable'),
        )
        request = transport._request(self.release, 'candidates', (first, second))
        reply = transport._reply(request, 'candidates', results)
        decoded = decode(reply, limit=32768)
        parsed = tuple(transport._candidate_result(item, expected, self.release)
                       for item, expected in zip(decoded['result']['results'], (first, second)))
        self.assertEqual(parsed, results)
        bad = dict(decoded['result']['results'][1])
        bad['expectation'] = decoded['result']['results'][0]['expectation']
        with self.assertRaisesRegex(Hold, 'candidates'):
            transport._candidate_result(bad, second, self.release)

    def test_result_requires_exactly_one_current_or_stable_hold(self):
        expected = self.expectation(1)
        with self.assertRaisesRegex(Hold, 'candidates'):
            transport.RawOrdinaryCandidateResult(expected, self.current(expected), 'held')
        with self.assertRaisesRegex(Hold, 'candidates'):
            transport.RawOrdinaryCandidateResult(expected, None, 'exception text is not a stable-code')

    def test_scope_read_binds_the_immediately_prior_native_issue(self):
        expectation = self.expectation(1)
        current = self.current(expectation)
        raw = transport._request(self.release, 'scope', expectation.hint, current)
        body = decode(raw, limit=32768)
        self.assertEqual(transport._current_issue(body['expected_issue']), current)
        changed = CurrentOrdinaryIssue(current.project, current.scope, current.issue_identifier,
            'f' * 64, current.eligible, current.claim_disposition,
            current.coordinator_epoch, current.installation_sha256)
        with self.assertRaisesRegex(Hold, 'ordinary_native_evidence_issue'):
            transport._request(self.release, 'scope', expectation.hint, changed)

    def test_request_and_refusal_share_digest_without_payload_or_retry(self):
        expectation = self.expectation(6)
        raw = transport._request(self.release, "candidates", (expectation,))
        reader = Mock(side_effect=Hold("ordinary_native_raw_candidate_tracker_eligibility"))
        serve = transport.bind_native_control_evidence_ingress(
            native_uid=1000, control_uid=1001, release_sha256=self.release,
            observe_native_scope=Mock(), observe_authority_issue=Mock(), observe_source=Mock(),
            observe_raw_candidates=reader)
        client = transport.bind_native_raw_candidates_client(
            endpoint=transport.OwnerEndpoint(Path("/example.sock"), 1000),
            control_uid=1001, release_sha256=self.release)
        sock = SimpleNamespace(family=socket.AF_UNIX, type=socket.SOCK_STREAM, sendall=Mock())
        with (self.assertLogs("uif.native.observation", "INFO") as logs,
              patch.object(transport.os, "geteuid", side_effect=[1000, 1001]),
              patch.object(transport, "_peer_equals"),
              patch.object(transport.socket, "socket") as connect,
              patch.object(transport, "_read_deadline", return_value=b"")):
            with self.assertRaises(Hold):
                serve(sock, raw, decode(raw, limit=32768))
            with self.assertRaises(Hold):
                client((expectation,))
        reader.assert_called_once()
        connect.return_value.__enter__.return_value.sendall.assert_called_once_with(raw)
        events = [json.loads(entry.getMessage()) for entry in logs.records]
        self.assertEqual([(e["role"], e["reason"], e["outcome"]) for e in events],
                         [("native", "evidence_tracker_eligibility", "hold"),
                          ("control", "evidence_empty", "eof")])
        self.assertEqual({e["operation"] for e in events}, {sha256(raw).hexdigest()})
        self.assertNotIn(expectation.hint.issue_id, str(events))

    def test_legacy_scope_request_keeps_one_argument_native_callback(self):
        expectation = self.expectation(1)
        observed = {'issue_id': expectation.hint.issue_id, 'identifier': 'UIF-1',
                    'scope_sha256': expectation.hint.scope_sha256}
        legacy = Mock(return_value=observed)
        ingress = transport.bind_native_control_evidence_ingress(
            native_uid=1000, control_uid=1001, release_sha256=self.release,
            observe_native_scope=legacy, observe_authority_issue=Mock(), observe_source=Mock())
        raw = transport._request(self.release, 'scope', expectation.hint)
        sock = SimpleNamespace(family=socket.AF_UNIX, type=socket.SOCK_STREAM,
                               sendall=Mock())
        with patch.object(transport.os, 'geteuid', return_value=1000), \
             patch.object(transport, '_peer_equals'):
            self.assertTrue(ingress(sock, raw, decode(raw, limit=32768)))
        legacy.assert_called_once_with(expectation.hint)
        sock.sendall.assert_called_once()


if __name__ == '__main__':
    unittest.main()


class PublisherSourceTransportTest(unittest.TestCase):
    def test_only_exact_canonical_source_is_allowed_for_root(self):
        from dataclasses import replace
        from pathlib import Path
        from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
        release = 'a' * 64
        source = SourcePin('maldous/uif', 'develop', 'b'*40, 'c'*40, 'd'*40)
        good = CurrentOrdinarySource(source, source.base, Path('/protected/bundle'), 'e'*64)
        reader = Mock(return_value=good)
        handler = transport.bind_native_publisher_source_ingress(native_uid=1000,
            release_sha256=release, observe_source=reader)
        sock = Mock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        with (patch.object(transport.os, 'geteuid', return_value=1000),
              patch.object(transport, '_peer_equals') as peer):
            raw = transport._request(release, 'source', source)
            record = decode(raw)
            self.assertTrue(handler(sock, raw, record))
            peer.assert_called_once_with(sock, 0)
            sock.sendall.assert_called_once_with(transport._reply(raw, 'source', good))
            reader.assert_called_once_with(source)
            for wrong in (record | {'kind': 'candidate'}, record | {'release_sha256': 'f'*64}):
                with self.assertRaisesRegex(Hold, 'foo_publisher_source_request'):
                    handler(sock, raw, wrong)
            wrong_source = replace(source, repository='maldous/offmenu')
            other = transport._request(release, 'source', wrong_source)
            with self.assertRaisesRegex(Hold, 'foo_publisher_source_scope'):
                handler(sock, other, decode(other))
            self.assertEqual(reader.call_count, 1)
            reader.return_value = replace(good, current_develop='f'*40)
            with self.assertRaisesRegex(Hold, 'foo_publisher_source_observation'):
                handler(sock, raw, record)
            self.assertEqual(sock.sendall.call_count, 1)
