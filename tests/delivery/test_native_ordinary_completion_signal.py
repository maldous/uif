from dataclasses import asdict, replace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.effect_authority import Completion
from uif.handoff_store import Hold, wire
from uif.stokowski_cloudflare.native_composition import (
    OrdinaryCompletionSignal, install_sinks, observe_ordinary_completion_signal,
)
from uif.stokowski_cloudflare.remote_authority import HistoricalClaimRequired

import test_native_read_only_settlement as fixture


class OrdinaryCompletionSignalTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.port = Mock()
        self.core = fixture.OrdinaryReadOnlySettlementTest(
            'test_fresh_no_write_suppresses_report_and_finishes_only_after_exact_acceptance')
        self.core.addCleanup = self.addCleanup
        with patch.object(fixture, 'install_sinks',
                          side_effect=lambda o, c: install_sinks(o, c, ordinary_completion_signal=self.port)):
            self.core.setUp()
        c = self.core
        c.grant = replace(c.grant, expected_grant_sha256='d'*64, attempts=(c.claim.attempt_id,))
        c.c._running.set((c.grant, c.claim))
        c.freeze_existing_report()

    async def test_signal_only_once_and_callback_ack_is_not_acceptance(self):
        c = self.core
        _, expected = c.c.read_only_completion_inputs(c.native,c.issue,c.attempt,c.grant,c.claim)
        grant_id = c.grant.claim(c.remote.identity).request_id
        signal = OrdinaryCompletionSignal(c.native.project_name, c.claim.lease.fence,
            c.claim.attempt_id, grant_id, c.grant.expected_grant_sha256, c.grant.scope_sha256, 1, expected)
        marker = c.journal / (grant_id + '.ordinary-completion-signal')

        def signal_port(actual):
            self.assertEqual(actual, signal)
            # The durable reservation must already exist before the port.
            self.assertEqual(marker.read_bytes(), wire(asdict(signal)))
            return {'completion': {'fence':asdict(c.claim.lease.fence),'accepted':True,'receipt_sha256':expected}}

        self.port.side_effect = signal_port
        for _ in range(2):
            self.assertFalse(await c.native._resume_settlement(c.issue,c.attempt))
            self.assertEqual(c.record['phase'],'report-unknown')
        self.port.assert_called_once_with(signal)
        c.accept()
        self.assertTrue(await c.native._resume_settlement(c.issue,c.attempt))
        self.assertEqual(c.record['phase'],'complete')
        self.port.assert_called_once_with(signal)

    async def test_lost_signal_stays_held_and_then_accepts_exact_remote_original(self):
        c = self.core
        self.port.side_effect = OSError('transport outcome unknown')
        for _ in range(2):
            self.assertFalse(await c.native._resume_settlement(c.issue,c.attempt))
        self.assertEqual(c.record['phase'],'report-unknown')
        self.assertFalse(any(row[0]=='/v1/release' for row in c.worker.calls))
        self.port.assert_called_once()
        c.accept()
        self.assertTrue(await c.native._resume_settlement(c.issue,c.attempt))
        self.port.assert_called_once()

    async def test_native_observer_recovers_retained_notice_without_sending(self):
        c = self.core
        path, expected = c.c.read_only_completion_inputs(c.native, c.issue, c.attempt, c.grant, c.claim)
        signal = OrdinaryCompletionSignal(c.native.project_name, c.claim.lease.fence,
            c.claim.attempt_id, c.grant.claim(c.remote.identity).request_id,
            c.grant.expected_grant_sha256, c.grant.scope_sha256, 1, expected)
        self.assertIsNone(observe_ordinary_completion_signal(path, signal))
        self.port.side_effect = OSError('lost before recipient')
        self.assertFalse(await c.native._resume_settlement(c.issue, c.attempt))
        self.assertEqual(observe_ordinary_completion_signal(path, signal), signal)
        self.assertEqual(c.record['phase'], 'report-unknown')
        with self.assertRaisesRegex(Hold, 'signal_original_changed'):
            observe_ordinary_completion_signal(path, replace(signal, completion_sha256='f'*64))
        with self.assertRaises(Hold):
            observe_ordinary_completion_signal(path, replace(signal, claim_request_id='../outside'))
        self.port.assert_called_once_with(signal)

    async def test_native_custody_supplies_protected_result_to_existing_reviewer(self):
        c = self.core
        _, expected = c.c.read_only_completion_inputs(c.native, c.issue, c.attempt, c.grant, c.claim)
        signal = OrdinaryCompletionSignal(c.native.project_name, c.claim.lease.fence,
            c.claim.attempt_id, c.grant.claim(c.remote.identity).request_id,
            c.grant.expected_grant_sha256, c.grant.scope_sha256, 1, expected)
        with self.assertRaisesRegex(Hold, 'review_notice_missing'):
            c.c.read_only_completion_inputs(c.native, c.issue, c.attempt, c.grant, c.claim,
                                            evidence_for=signal)
        self.assertFalse(await c.native._resume_settlement(c.issue, c.attempt))
        resolved = c.c.read_only_completion_inputs(c.native, c.issue, c.attempt, c.grant, c.claim,
                                                    evidence_for=signal)
        self.assertEqual(resolved.retained_signal, signal)
        self.assertEqual(resolved.result_text, c.attempt.result_text)
        self.assertIsInstance(resolved.result_raw, bytes)
        self.assertIsInstance(resolved.intent_raw, bytes)
        self.assertEqual(resolved.report_disposition, 'exact-original-absent')
        with self.assertRaisesRegex(Hold, 'review_current_original'):
            c.c.read_only_completion_inputs(c.native, c.issue, c.attempt, c.grant, c.claim,
                                            evidence_for=replace(signal, run=2))
        self.port.assert_called_once_with(signal)

    async def test_already_accepted_remote_completion_never_signals(self):
        c = self.core
        c.accept()
        self.assertTrue(await c.native._resume_settlement(c.issue,c.attempt))
        self.port.assert_not_called()
        self.assertFalse(list(c.journal.glob('*.ordinary-completion-signal')))

    async def test_legacy_historical_and_unknown_receipt_do_not_signal(self):
        c = self.core
        original = c.grant
        c.grant = replace(original, expected_grant_sha256=None)
        c.c._running.set((c.grant,c.claim))
        self.assertFalse(await c.native._resume_settlement(c.issue,c.attempt))
        c.grant = original
        c.c._running.set((c.grant,c.claim))
        c.worker.completion = Completion(c.claim.lease.fence, True, 'e'*64)
        self.assertFalse(await c.native._resume_settlement(c.issue,c.attempt))
        c.worker.completion = None
        c.c._running.set(None)
        c.c.remote.read_claim = Mock(side_effect=HistoricalClaimRequired('historical'))
        c.c.settle_historical_read_only = AsyncMock(return_value=False)
        self.assertFalse(await c.native._resume_settlement(c.issue,c.attempt))
        c.c.settle_historical_read_only.assert_awaited_once()
        self.port.assert_not_called()
        self.assertFalse(list(c.journal.glob('*.ordinary-completion-signal')))
