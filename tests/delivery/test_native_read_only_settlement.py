"""Ordinary native no-write completion uses exact originals and one release."""
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

import test_native_remote_authority as fixture
from uif.effect_authority import Completion
from uif.handoff_store import Hold, wire
from uif.stokowski_cloudflare.native_composition import NativeComposition, _COMMENT_SLOTS, _retain_handoff_original, install_sinks
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding


class OrdinaryReadOnlySettlementTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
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
        self.c.installation = lambda: {'assignments': {fixture.ISSUE: {
            'workspace_binding': {'path': str(self.path)}, 'write_roots': [], 'source_overlays': {}}}}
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

    async def test_writable_grant_keeps_native_report_and_settlement(self):
        self.no_write = False
        await self.native._publish_run_report(self.issue, self.attempt, self.path, 'investigate')
        self.native_report.assert_awaited_once()
        self.assertFalse(await self.native._resume_settlement(self.issue, self.attempt))
        self.native_resume.assert_awaited_once()
