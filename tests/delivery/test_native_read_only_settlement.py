"""Ordinary native no-write completion uses exact originals and one release."""
from dataclasses import asdict, replace
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from io import BytesIO
from unittest.mock import AsyncMock, Mock, patch

import test_native_remote_authority as fixture
from uif.effect_authority import Completion
from uif.handoff_store import Hold, decode, wire
from uif.stokowski_cloudflare.native_composition import NativeComposition, _COMMENT_SLOTS, _retain_handoff_original, install_sinks
from uif.stokowski_cloudflare.remote_authority import AccessTransport, AuthorityUnavailable, HistoricalClaimRequired
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding


class OrdinaryReadOnlySettlementTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'original'
        self.path.mkdir(mode=0o700)
        self.journal = self.path / '.git/uif-original-effects'
        self.journal.mkdir(mode=0o700, parents=True)
        (self.path / '.stokowski').mkdir()
        self.file = self.path / '.stokowski/settlement.json'
        self.worker, self.remote = fixture.make()
        self.grant = fixture.GRANT
        self.claim = replace(fixture.RECORD, attempt_id='investigate')
        self.worker.claim = self.claim
        req = self.grant.claim(fixture.OWNER)
        self.worker.original = dict(request_id=req.request_id, request_kind=req.kind,
            request_sha256=fixture.transition_request_sha256(req), lease=asdict(self.claim.lease))
        self.worker.receipt = None
        self.no_write = True
        self.report_lookups = []
        original_request = self.worker.request

        def request(path, data=None, **kwargs):
            if path == '/v1/claim/no-write':
                self.assertEqual(data, {'fence': asdict(self.claim.lease.fence), 'attempt_id': self.claim.attempt_id})
                return {'no_write': self.no_write}
            if path == '/v1/linear/receipt':
                self.assertIs(kwargs.get('allow_absent'), True)
                self.report_lookups.append(data)
                if isinstance(self.worker.receipt, Exception):
                    raise self.worker.receipt
                return self.worker.receipt
            return original_request(path, data, **kwargs)

        self.worker.request = request
        self.c = NativeComposition(self.remote, '/fixture',
                                   managed_codex=object.__new__(StockCodexBinding))
        info = self.path.stat()
        self.c.installation = lambda: {'workspace_root': str(self.path.parent),
            'assignments': {fixture.ISSUE: {'scope_sha256': self.grant.scope_sha256,
                'workspace_binding': {'path': str(self.path), 'original_claim_id': req.request_id,
                                      'device': info.st_dev, 'inode': info.st_ino},
                'write_roots': [], 'source_overlays': {}}}}
        self.c.assignment = lambda *args: self.grant
        self.c.verify_workspace = Mock(return_value=self.path)
        self.c._first_workspace = Mock()
        self.c._running.set((self.grant, self.claim))
        self.issue = SimpleNamespace(id=fixture.ISSUE, identifier='UIF-fixture')
        self.record = dict(issue_id=fixture.ISSUE, state='investigate', run=1, session_id='investigate',
            scope_sha256=self.grant.scope_sha256, phase='report-unknown', kind='worker',
            original_status='succeeded', report_posted=False, result_text='original result')
        self.attempt = SimpleNamespace(state_name='investigate', session_id='investigate',
            status='succeeded', settlement_record=self.record, result_text='original result', error=None)
        test = self

        class Native:
            project_name = 'OffMenu'
            _issue_state_runs = {fixture.ISSUE: 1}

            def _states_for(self, issue):
                return {'investigate': SimpleNamespace(publication=None, admission_review=False)}

            def _settlement_path(self, issue):
                return test.path

            def _save_settlement(self, issue, record):
                test.file.write_bytes(wire(record))

            def _finish_worker_bookkeeping(self, issue, attempt):
                self.running.pop(issue.id)
                self.finished += 1

        for name in (*_COMMENT_SLOTS, '_reconcile', '_resume_settlement'):
            setattr(Native, name, AsyncMock(return_value=False))
        self.native_report = Native._publish_run_report
        self.native_resume = Native._resume_settlement
        install_sinks(SimpleNamespace(publication_mod=SimpleNamespace(),
            Orchestrator=Native, LinearClient=object, logger=Mock()), self.c)
        self.native = Native()
        self.native.running = {fixture.ISSUE: self.attempt}
        self.native.finished = 0
        _, original_id = self.c._managed_codex_original(fixture.ISSUE, self.claim.attempt_id)
        fence = self.claim.lease.fence
        self.intent = wire({'schema': 'uif.native-codex-intent/1', 'fence': asdict(fence),
                            'attempt_id': self.claim.attempt_id, 'original_id': original_id,
                            'route': {'kind': 'stock-codex'}})
        intent = _retain_handoff_original(self.journal, original_id + '.codex-intent', self.intent, 8192)
        self.result = wire({'schema': 'uif.native-codex-result/1', 'intent_sha256': intent.producer_sha256,
                            'status': 'succeeded', 'result_text': self.attempt.result_text})
        _retain_handoff_original(self.journal, original_id + '.codex-result', self.result, 256 * 1024)

    def accept(self):
        _, expected = self.c.read_only_completion_inputs(self.native, self.issue, self.attempt,
                                                         self.grant, self.claim)
        self.worker.completion = Completion(self.claim.lease.fence, True, expected)
        return expected

    def freeze_existing_report(self):
        body = 'Exact earlier report body'
        self.record['expected_report_body'] = body
        operation = self.c._linear_operation(self.claim.lease.fence, self.claim.attempt_id,
                                           '_publish_run_report', 'comment', {'body': body})
        _retain_handoff_original(self.journal, operation.original_id + '.linear',
                                 wire(asdict(operation)), 8192)
        return operation

    async def test_fresh_no_write_suppresses_report_and_finishes_only_after_exact_acceptance(self):
        await self.native._publish_run_report(self.issue, self.attempt, self.path, 'investigate')
        self.native_report.assert_not_awaited()
        self.assertIs(self.record['no_write_report_suppressed'], True)
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.worker.completion = Completion(self.claim.lease.fence, True, 'a' * 64)
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        expected = self.accept()
        self.assertTrue(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(self.record['no_write_completion_sha256'], expected)
        self.assertEqual(self.record['phase'], 'complete')
        self.assertIs(self.record['report_posted'], False)
        self.assertEqual(self.native.finished, 1)
        self.c.try_release(self.grant, self.path)
        self.assertEqual(sum(path == '/v1/release' for path, _, _ in self.worker.calls), 1)
        self.native_resume.assert_not_awaited()

    async def test_old_exact_report_absence_and_unknown_existing_row_differ(self):
        original = self.freeze_existing_report()
        self.worker.receipt = Hold('authority_http_409')
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(self.record['phase'], 'report-unknown')
        self.worker.receipt = {'id': 'posted', 'receipt_sha256': 'a' * 64}
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.worker.receipt = None
        expected = self.accept()
        self.assertTrue(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(self.record['no_write_completion_sha256'], expected)
        self.assertTrue(all(x == {'operation': asdict(original)} for x in self.report_lookups))
        self.native_report.assert_not_awaited()
        self.native_resume.assert_not_awaited()

    async def test_disposition_cannot_follow_a_different_frozen_body(self):
        self.freeze_existing_report()
        self.accept()
        self.record['expected_report_body'] += ' changed'
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(self.record['phase'], 'report-unknown')
        self.assertFalse(any(path == '/v1/release' for path, _, _ in self.worker.calls))
        self.native_resume.assert_not_awaited()

    async def test_interrupted_local_settlement_leaves_claim_and_recovers_same_release(self):
        self.freeze_existing_report()
        self.accept()
        save = self.native._save_settlement
        self.native._save_settlement = Mock(side_effect=OSError('interrupted checkpoint'))
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(self.record['phase'], 'report-unknown')
        self.assertFalse(any(path == '/v1/release' for path, _, _ in self.worker.calls))
        self.native._save_settlement = save
        self.native._save_settlement(self.issue, self.record)
        restarted = NativeComposition(self.remote, '/fixture')
        restarted.installation = self.c.installation
        restarted.try_release(self.grant, self.path)
        self.assertFalse(any(path == '/v1/release' for path, _, _ in self.worker.calls))
        self.c._running.set(None)
        self.assertTrue(await self.native._resume_settlement(self.issue, self.attempt))
        restarted.try_release(self.grant, self.path)
        self.assertEqual(sum(path == '/v1/release' for path, _, _ in self.worker.calls), 1)

    async def test_cold_ordinary_release_requires_exact_workspace_and_terminal_record(self):
        self.freeze_existing_report()
        self.accept()
        with patch.object(self.c, 'try_release', side_effect=OSError('interrupt before release')):
            self.assertTrue(await self.native._resume_settlement(self.issue, self.attempt))
        original = self.file.read_bytes()
        self.assertEqual(decode(original)['phase'], 'complete')

        retained = self.path.with_name('retained')
        self.path.rename(retained)
        copytree(retained, self.path)
        restarted = NativeComposition(self.remote, '/fixture')
        from uif.stokowski_cloudflare.native_provisioned_assignments import AssignmentView
        config = self.c.installation()
        item = config['assignments'][fixture.ISSUE]
        record = {'project':'OffMenu', 'assignment':item}
        lookup = Mock(side_effect=lambda _, prefilter=None: record
                      if prefilter is None or prefilter(record) else None)
        config['assignments'] = AssignmentView({}, lookup, lambda: iter((fixture.ISSUE,)))
        restarted.installation = lambda: config
        restarted.assignment = self.c.assignment
        native = SimpleNamespace(project_name='OffMenu', running={})
        await restarted.receive_pending(native)
        lookup.assert_not_called()

        def releases():
            return sum(path == '/v1/release' for path, _, _ in self.worker.calls)

        restarted.receive_late_completions(native)
        self.assertEqual(releases(), 0)
        self.assertFalse(any(self.journal.glob('*.released')))
        self.path.rename(self.path.with_name('replacement'))
        retained.rename(self.path)

        for key, wrong in (('issue_id', 'another-issue'), ('session_id', 'another-session'),
                           ('scope_sha256', 'e' * 64), ('report_posted', True)):
            self.file.write_bytes(wire({**decode(original), key:wrong}))
            restarted.receive_late_completions(native)
            self.assertEqual(releases(), 0)
        self.file.write_bytes(original)

        restarted.receive_late_completions(native)
        calls = list(self.worker.calls)
        restarted.receive_late_completions(native)
        self.assertEqual(calls, self.worker.calls)
        self.assertEqual(releases(), 1)
        self.assertTrue(any(self.journal.glob('*.released')))

    async def test_writable_grant_keeps_native_report_and_settlement(self):
        self.no_write = False
        await self.native._publish_run_report(self.issue, self.attempt, self.path, 'investigate')
        self.native_report.assert_awaited_once()
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.native_resume.assert_awaited_once()


    def historical(self, *, refusal=None):
        self.freeze_existing_report()
        expected = self.accept()
        self.c._running.set(None)
        self.history = {'lease': asdict(self.claim.lease), 'completion': asdict(self.worker.completion),
                        'control_epoch': self.claim.lease.fence.coordinator_epoch}
        self.claim_refusal = refusal or HistoricalClaimRequired('authority_historical_original_required')
        self.release_calls = []
        self.release_fault = None
        self.release_after_commit = False
        old = self.worker.request
        def request(path, data=None, **kwargs):
            if path == '/v1/claim/read':
                raise self.claim_refusal
            if path == '/v1/completion/historical/read':
                self.assertEqual(data, {'fence': asdict(self.claim.lease.fence), 'attempt_id': self.claim.attempt_id,
                    'claim_request_id': self.grant.claim(fixture.OWNER).request_id})
                self.assertTrue(kwargs['allow_absent'])
                return self.history
            if path == '/v1/release':
                self.release_calls.append(data)
                self.assertIn(b'"phase":"complete"', self.file.read_bytes())
                if self.release_fault is not None and not self.release_after_commit:
                    raise self.release_fault
                result = old(path, data, **kwargs)
                if self.release_fault is not None:
                    raise self.release_fault
                return result
            return old(path, data, **kwargs)
        self.worker.request = request
        return expected

    async def test_historical_settlement_releases_once_after_local_commit(self):
        expected = self.historical()
        self.assertTrue(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(self.record['no_write_completion_sha256'], expected)
        self.assertIs(self.record['historical_no_write'], True)
        self.assertIs(self.record['report_posted'], False)
        self.assertEqual(self.native.finished, 1)
        self.c.try_release(self.grant, self.path)
        self.assertEqual(len(self.release_calls), 1)
        self.native_report.assert_not_awaited()
        self.native_resume.assert_not_awaited()

    async def test_generic_access_denial_never_selects_historical(self):
        self.historical(refusal=Hold('authority_http_403'))
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(self.record['phase'], 'report-unknown')
        self.assertFalse(self.release_calls)
        self.assertFalse(any(self.journal.glob('*.historical-*')))

    async def test_historical_missing_or_wrong_receipt_and_unresolved_report_stay_held(self):
        self.historical()
        good = self.history
        for bad in (None, {**good, 'lease': {**good['lease'], 'expires_at': True}},
                    {**good, 'completion': {**good['completion'], 'receipt_sha256': 'e' * 64}}):
            self.history = bad
            self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.history = good
        for ambiguous in (Hold('authority_http_409'), {'id': 'posted'}):
            self.worker.receipt = ambiguous
            self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(self.record['phase'], 'report-unknown')
        self.assertFalse(self.release_calls)
        self.assertFalse(any(self.journal.glob('*.historical-*')))

    async def test_historical_crash_before_local_commit_does_not_release(self):
        self.historical()
        save = self.native._save_settlement
        self.native._save_settlement = Mock(side_effect=OSError('interrupt local durability'))
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.c.try_release(self.grant, self.path)
        self.assertTrue(any(self.journal.glob('*.historical-read-only-completion')))
        self.assertFalse(self.release_calls)
        self.native._save_settlement = save
        self.assertTrue(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(len(self.release_calls), 1)

    async def test_historical_unknown_release_never_sends_again(self):
        self.historical()
        self.release_fault = AuthorityUnavailable('authority_transport_outcome_unknown')
        self.assertTrue(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertTrue(any(self.journal.glob('*.historical-release-intent')))
        self.history = None  # The original lookup remains legal without a current claim.
        restarted = NativeComposition(self.remote, '/fixture')
        restarted.installation = self.c.installation
        restarted.try_release(self.grant, self.path)
        self.assertFalse(any(self.journal.glob('*.released')))
        self.assertEqual(len(self.release_calls), 1)

    async def test_cold_historical_release_requires_commissioned_workspace_identity(self):
        self.historical()
        # Crash after committing the local terminal record, before release.
        with patch.object(self.c, 'try_release', side_effect=OSError('interrupt before release')):
            self.assertTrue(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(decode(self.file.read_bytes())['phase'], 'complete')
        self.assertFalse(self.release_calls)

        retained = self.path.with_name('retained')
        self.path.rename(retained)
        copytree(retained, self.path)
        replacement = self.path.with_name('replacement')
        restarted = NativeComposition(self.remote, '/fixture')
        restarted.installation = self.c.installation
        restarted.assignment = self.c.assignment
        native = SimpleNamespace(project_name='OffMenu', running={})
        restarted.receive_late_completions(native)
        self.assertFalse(self.release_calls)
        self.assertFalse(any(self.journal.glob('*.historical-release-intent')))

        self.path.rename(replacement)
        retained.rename(self.path)
        restarted.receive_late_completions(native)
        self.assertEqual(len(self.release_calls), 1)
        self.assertTrue(any(self.journal.glob('*.released')))

    async def test_historical_lost_release_ack_reconciles_original(self):
        self.historical()
        self.release_fault = AuthorityUnavailable('authority_transport_outcome_unknown')
        self.release_after_commit = True
        self.assertTrue(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertTrue(any(self.journal.glob('*.released')))
        self.c.try_release(self.grant, self.path)
        self.assertEqual(len(self.release_calls), 1)

    async def test_historical_release_checks_attested_control_epoch(self):
        self.historical()
        self.history['control_epoch'] += 1  # not the currently commissioned control epoch
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.assertEqual(self.record['phase'], 'report-unknown')
        self.assertFalse(self.release_calls)
        self.assertFalse(any(self.journal.glob('*.historical-release-intent')))


class HistoricalClaimTransportTest(unittest.TestCase):
    def test_only_exact_typed_receiver_errors_choose_historical_recovery(self):
        cases = ((403, 'application/json', b'{"error":"issue_grant_not_current"}', HistoricalClaimRequired),
                 (409, 'application/json', b'{"error":"stopped_expired_or_superseded"}', HistoricalClaimRequired),
                 (403, 'application/json', b'{"error":"peer_role_not_granted"}', Hold),
                 (403, 'text/html', b'{"error":"issue_grant_not_current"}', Hold),
                 (403, 'application/json', b'{"error":"issue_grant_not_current","other":true}', Hold),
                 (409, 'application/json', b'{"error":"claim_fence_changed"}', Hold))
        t = AccessTransport('https://authority.example.test', '/fixture')
        for status, media, body, expected in cases:
            with self.subTest(status=status, media=media, body=body), \
                    patch('uif.stokowski_cloudflare.remote_authority.protected_record',
                          return_value={'client_id': 'fixture', 'client_secret': 'fixture'}), \
                    patch('uif.stokowski_cloudflare.remote_authority.HTTPSConnection') as connect:
                response = SimpleNamespace(status=status, read=BytesIO(body).read,
                                           getheader=lambda *args: media)
                connect.return_value.getresponse.return_value = response
                with self.assertRaises(expected) as caught:
                    t.request('/v1/claim/read', {})
                self.assertIs(type(caught.exception), expected)
