"""Standalone owner-port qualification: no real Linear or authority writes."""
import asyncio
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.handoff_store import digest
from uif.stokowski_native_terminal_settlement import (
    NativeTerminalReceipt, ProtectedNativeTerminalPort, install_native_terminal_settlement,
)


class TerminalSettlementTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.issue = SimpleNamespace(id='issue-id', identifier='UIF-9', state='In Progress')
        self.binding = dict(issue='UIF-9', issue_id='issue-id', state='independent-review', run=1,
            scope_sha256='a'*64, candidate='b'*40, branch='candidate', repo='maldous/uif', base='develop',
            kind='git', invocation='c'*32, integration_baseline='d'*40, human_context_sha256='e'*64)
        self.value = dict(binding=self.binding, accepted_review={'accepted': True},
                          publication_intent={'binding': self.binding, 'operation': 'f'*32})
        self.publication = SimpleNamespace(scope=lambda _: 'a'*64,
            accepted=Mock(side_effect=lambda *_: deepcopy(self.value)), observe=Mock(return_value='merged'),
            canonical=Mock(return_value={'verified': True}))
        self.record = dict(issue_id=self.issue.id, identifier=self.issue.identifier, state='publish',
            run=1, scope_sha256='a'*64, kind='worker', phase='transition', event='complete', target='done',
            report_posted=True, publication_event='complete', expected_report_body='published report',
            post_disposition={'publication_receipt': {'verified': True}})
        self.attempt = SimpleNamespace(settlement_record=self.record, error=None, status='settling')
        self.tracker = SimpleNamespace(fetch_issue=AsyncMock(side_effect=lambda *_: self.issue),
                                       update_issue_state=AsyncMock(return_value=False))
        fixture = self

        class Core:
            async def _resume_settlement(self, issue, attempt):
                fixture.fallback_calls += 1
                return 'predecessor'

        self.Core = Core
        self.predecessor = Core._resume_settlement
        self.owner = Core()
        self.fallback_calls = 0
        self.owner.project_name = 'UIF'
        self.owner._states_for = lambda _: dict(publish=SimpleNamespace(
            publication={'role': 'publish'}, transitions={'complete': 'done'}), done=SimpleNamespace(type='terminal', linear_state='terminal'))
        self.owner.running = {self.issue.id: self.attempt}
        self.owner._tasks = {}
        self.owner.claimed = {self.issue.id}
        self.owner.completed = set()
        self.owner._pending_gates = {}
        self.owner._issue_state_runs = {self.issue.id: 1}
        self.owner._issue_current_state = {self.issue.id: 'publish'}
        self.owner.pool = SimpleNamespace(is_paused=lambda _: False)
        self.owner.cfg = SimpleNamespace(linear_states=SimpleNamespace(terminal=['Done', 'Canceled']), tracker=SimpleNamespace(project_slug='fixture'),
                                         terminal_linear_states=lambda: ['Done', 'Canceled'])
        self.owner._ensure_linear_client = lambda: self.tracker
        self.owner._settlement_path = lambda _: Path('/fixture/UIF-9')
        self.owner._delivery_authority = lambda value: value
        self.owner._publication_comments = AsyncMock(return_value=[{'id': 'comment', 'body': 'published report'}])
        self.owner._publication_receipts = {self.issue.id: {'verified': True}}
        self.saves = []
        self.owner._save_settlement = lambda *_: self.saves.append(deepcopy(self.record))
        self.owner._observe_terminal = Mock(return_value=True)
        self.owner.ledger = SimpleNamespace(record_terminal=Mock())
        self.owner._finish_worker_bookkeeping = Mock()
        self.receipt = None
        self.submitted = []
        self.submit_mode = 'success'

        async def submit(request):
            self.assertTrue(self.saves[-1]['attempted'])
            self.assertEqual(self.saves[-1]['native_terminal_original'], asdict(request.original))
            await request.assert_current()
            self.submitted.append(request.original)
            if self.submit_mode == 'lost':
                raise TimeoutError('lost original acknowledgement')
            if self.submit_mode == 'refuse':
                self.receipt = self.make_receipt(request.original, 'refused')
                return
            self.issue.state = request.original.target_state
            self.receipt = self.make_receipt(request.original)

        self.submit = AsyncMock(side_effect=submit)
        self.read = AsyncMock(side_effect=lambda _: self.receipt)
        self.port = ProtectedNativeTerminalPort('UIF', 'maldous/uif', self.submit, self.read)
        install_native_terminal_settlement(Core, self.publication, self.port,
            resolve_linear_state=lambda key, _: key)

    def make_receipt(self, original, outcome='applied'):
        return NativeTerminalReceipt(original.operation, digest(asdict(original)), outcome, '9'*64)

    async def settle(self):
        self.owner._tasks[self.issue.id] = asyncio.current_task()
        return await self.owner._resume_settlement(self.issue, self.attempt)

    def install_release(self, *, selected=True, terminal=True, legacy=False):
        try:
            from stokowski.config import LinearStatesConfig, _resolve_linear_state_name
        except ImportError:
            self.skipTest('requires retained native Core fixture')
        self.owner.cfg.linear_states = LinearStatesConfig(terminal=['Done', 'Canceled'])
        from uif.provider_discovery import NormalProviderDiscovery
        from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
        from uif.stokowski_foo_delivery_site import FooDeliveryPorts
        from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
        from uif.stokowski_native_provider_runner import NativeStagePolicy
        discovery = NormalProviderDiscovery((), clock=lambda: 10, interval=30, timeout=2)
        native_owner = OrdinaryRouteOwner(Path('/fixture'),
            '00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002',
            'maldous/uif', 'a'*40, (), frozenset({'author', 'publish'}))
        release = MixedRoutingRelease(discovery, native_owner,
            delivery_ports=FooDeliveryPorts(terminal=self.port if terminal else None),
            native_stage_policies={'publish': NativeStagePolicy('publish', legacy=legacy)},
            native_managed_projects=frozenset({'UIF'}) if selected else None)
        self.Core._resume_settlement = self.predecessor
        with patch('uif.stokowski_mixed_routing.install_provider_roster'), \
                patch('uif.stokowski_mixed_routing.install_prepared_author'):
            # The actual ordinary release installer must mount the terminal
            # adapter. Neither this callback nor its function is mocked.
            native = SimpleNamespace(Orchestrator=self.Core,
                                     _resolve_linear_state_name=_resolve_linear_state_name)
            bind_mixed_routing(release)(native, self.publication)

    async def test_installed_ordinary_release_calls_terminal_adapter(self):
        self.install_release()
        self.assertTrue(await self.settle())
        self.submit.assert_awaited_once()
        self.assertEqual(self.fallback_calls, 0)
        self.assertEqual(self.read.await_count, 3)
        self.assertTrue(all(call.args == (self.submitted[0],) for call in self.read.await_args_list))
        self.tracker.update_issue_state.assert_not_awaited()

    async def test_installed_selected_release_without_owner_port_holds(self):
        self.install_release(terminal=False)
        self.assertFalse(await self.settle())
        self.assertIn('owner binding unavailable', self.attempt.error)
        self.assertNotIn('native_terminal_original', self.record)
        self.submit.assert_not_awaited()
        self.owner._observe_terminal.assert_not_called()
        self.assertEqual(self.fallback_calls, 0)

    async def test_unselected_release_cannot_enroll_terminal_owner_port(self):
        with self.assertRaisesRegex(ValueError, 'terminal owner binding'):
            self.install_release(selected=False, terminal=True)
        self.submit.assert_not_awaited()

    async def test_installed_release_preserves_explicit_legacy_stage(self):
        self.install_release(legacy=True, terminal=False)
        self.assertEqual(await self.settle(), 'predecessor')
        self.submit.assert_not_awaited()
        self.read.assert_not_awaited()

    async def test_installed_unselected_release_preserves_legacy_path(self):
        self.install_release(selected=False, terminal=False)
        self.assertEqual(await self.settle(), 'predecessor')
        self.submit.assert_not_awaited()
        self.read.assert_not_awaited()

    async def test_owner_original_and_independent_readbacks_complete_without_legacy_writer(self):
        self.assertTrue(await self.settle())
        self.submit.assert_awaited_once()
        self.assertEqual(self.read.await_count, 3)
        self.assertTrue(all(call.args == (self.submitted[0],) for call in self.read.await_args_list))
        self.assertGreaterEqual(self.tracker.fetch_issue.await_count, 3)
        self.assertEqual(self.record['terminal_readback'], {'id': self.issue.id, 'state': 'Done'})
        self.assertEqual(self.record['native_terminal_receipt'], asdict(self.receipt))
        self.owner.ledger.record_terminal.assert_called_once()
        self.owner._finish_worker_bookkeeping.assert_called_once()
        self.tracker.update_issue_state.assert_not_awaited()
        self.assertEqual(self.fallback_calls, 0)

    async def test_report_unknown_recovers_normal_report_before_terminal_intent(self):
        self.record.update(phase='report-unknown', report_posted=False)
        self.record['post_disposition'].update(event='complete', target='done',
            publication_event='complete', report={'verdict': 'published'})
        self.assertTrue(await self.settle())
        self.assertEqual(self.saves[0]['phase'], 'transition')
        self.assertNotIn('native_terminal_original', self.saves[0])
        self.assertEqual(self.fallback_calls, 0)
        self.tracker.update_issue_state.assert_not_awaited()

    def install_preflight(self, preflight):
        self.Core._resume_settlement = self.predecessor
        install_native_terminal_settlement(self.Core, self.publication,
            replace(self.port, preflight=preflight), resolve_linear_state=lambda key, _: key)

    async def test_readiness_wait_is_pre_intent_and_later_poll_can_submit_once(self):
        ready = False

        async def preflight(original):
            self.assertNotIn('native_terminal_original', self.record)
            self.assertFalse(self.record.get('attempted', False))
            self.assertEqual(original.candidate, self.binding['candidate'])
            return ready

        prepare = AsyncMock(side_effect=preflight)
        self.install_preflight(prepare)
        self.assertFalse(await self.settle())
        self.assertNotIn('native_terminal_original', self.record)
        self.assertNotIn('attempted', self.record)
        self.submit.assert_not_awaited()
        self.read.assert_not_awaited()
        self.assertEqual(self.saves, [])
        ready = True
        self.assertTrue(await self.settle())
        self.submit.assert_awaited_once()
        self.assertEqual(prepare.await_count, 2)

    async def test_cancelled_or_failed_readiness_never_creates_effect_intent(self):
        prepare = AsyncMock(side_effect=ValueError('deployment readback not ready'))
        self.install_preflight(prepare)
        self.assertFalse(await self.settle())
        self.assertNotIn('native_terminal_original', self.record)
        self.assertNotIn('attempted', self.record)
        prepare.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.settle()
        self.assertNotIn('native_terminal_original', self.record)
        self.assertNotIn('attempted', self.record)
        self.submit.assert_not_awaited()

    async def test_waiting_readiness_can_resume_on_a_cold_owner(self):
        self.install_preflight(AsyncMock(return_value=False))
        self.assertFalse(await self.settle())
        saved = deepcopy(self.record)
        self.assertNotIn('attempted', saved)
        self.submit.assert_not_awaited()
        # A new owner loads the same retained publication settlement. No
        # terminal original was persisted and no effect was submitted.
        self.setUp()
        self.record.clear()
        self.record.update(saved)
        self.install_preflight(AsyncMock(return_value=True))
        self.assertTrue(await self.settle())
        self.submit.assert_awaited_once()

    async def test_retained_unknown_original_skips_readiness_and_never_resubmits(self):
        prepare = AsyncMock(return_value=True)
        self.install_preflight(prepare)
        self.submit_mode = 'lost'
        self.assertFalse(await self.settle())
        original = self.submitted[0]
        prepare.side_effect = AssertionError('retained original must only reconcile')
        self.assertFalse(await self.settle())
        self.issue.state = 'Done'
        self.receipt = self.make_receipt(original)
        self.assertTrue(await self.settle())
        prepare.assert_awaited_once()
        self.submit.assert_awaited_once()

    async def test_readiness_cannot_commit_after_custody_or_publication_changes(self):
        async def preflight(_):
            self.owner.pool.is_paused = lambda _: True
            return True

        self.install_preflight(preflight)
        self.assertFalse(await self.settle())
        self.assertNotIn('native_terminal_original', self.record)
        self.submit.assert_not_awaited()

    async def test_legacy_attempted_original_never_reenters_readiness(self):
        prepare = AsyncMock(return_value=True)
        self.install_preflight(prepare)
        self.record['attempted'] = True
        self.assertEqual(await self.settle(), 'predecessor')
        prepare.assert_not_awaited()

    async def test_lost_ack_reconciles_same_original_without_resubmit(self):
        self.submit_mode = 'lost'
        self.assertFalse(await self.settle())
        original = self.submitted[0]
        self.issue.state = 'Done'
        # Factual Done alone cannot establish this original's effect.
        self.assertFalse(await self.settle())
        self.owner.ledger.record_terminal.assert_not_called()
        self.receipt = self.make_receipt(original)
        self.assertTrue(await self.settle())
        self.submit.assert_awaited_once()

    async def test_denied_original_never_retried_even_after_external_done(self):
        self.submit_mode = 'refuse'
        self.assertFalse(await self.settle())
        self.issue.state = 'Done'
        self.assertFalse(await self.settle())
        self.submit.assert_awaited_once()
        self.owner.ledger.record_terminal.assert_not_called()
        self.assertEqual(self.record['phase'], 'transition')
        self.assertIn('refused original', self.attempt.error)

    async def test_legacy_attempted_original_delegates_without_new_intent(self):
        self.record['attempted'] = True
        self.assertEqual(await self.settle(), 'predecessor')
        self.assertNotIn('native_terminal_original', self.record)
        self.submit.assert_not_awaited()
        self.read.assert_not_awaited()

    async def test_unpublished_or_changed_report_or_external_terminal_cannot_close(self):
        for failure in ['publication', 'report', 'terminal', 'scope', 'custody', 'partial']:
            with self.subTest(failure=failure):
                self.publication.observe.return_value = 'open' if failure == 'publication' else 'merged'
                self.owner._publication_comments.return_value = [] if failure == 'report' else [{'id': 'comment', 'body': 'published report'}]
                self.issue.state = 'Done' if failure == 'terminal' else 'In Progress'
                self.publication.scope = lambda _: '0'*64 if failure == 'scope' else 'a'*64
                self.owner.pool.is_paused = lambda _: failure == 'custody'
                self.value['acceptance_kind'] = 'contribution' if failure == 'partial' else None
                self.assertFalse(await self.settle())
                self.submit.assert_not_awaited()
                self.owner.ledger.record_terminal.assert_not_called()

    async def test_original_destination_readback_changes_after_tracker_read_holds(self):
        async def read(original):
            if self.read.await_count >= 3:
                return self.make_receipt(original, 'refused')
            return self.receipt
        self.read.side_effect = read
        self.assertFalse(await self.settle())
        self.owner._observe_terminal.assert_not_called()
        self.owner.ledger.record_terminal.assert_not_called()
        self.assertEqual(self.record['phase'], 'transition')

    async def test_merged_state_without_canonical_checks_and_ancestry_cannot_close(self):
        self.publication.canonical.side_effect = ValueError('canonical checks unavailable')
        self.assertFalse(await self.settle())
        self.submit.assert_not_awaited()
        self.owner.ledger.record_terminal.assert_not_called()

    async def test_parsed_production_core_terminal_key_uses_configured_primary(self):
        try:
            from stokowski.config import _parse_states, _resolve_linear_state_name, LinearStatesConfig
        except ImportError:
            self.skipTest('requires retained native Core fixture')
        states = _parse_states({'publish': {'type': 'agent', 'publication': {'role': 'publish'},
                               'transitions': {'complete': 'done'}},
                               'done': {'type': 'terminal', 'linear_state': 'terminal'}})
        self.assertEqual(states['done'].linear_state, 'terminal')
        self.owner.cfg.linear_states = LinearStatesConfig(terminal=['Resolved', 'Canceled'])
        self.owner.cfg.terminal_linear_states = lambda: list(self.owner.cfg.linear_states.terminal)
        self.owner._states_for = lambda _: states
        # The production scalar resolver returns the literal key, while
        # Core._transition explicitly selects the configured primary name.
        self.assertEqual(_resolve_linear_state_name('terminal', self.owner.cfg.linear_states), 'terminal')
        self.assertTrue(await self.settle())
        self.assertEqual(self.submitted[0].target_state, 'Resolved')

    async def test_conflicting_or_ambiguous_terminal_mapping_holds_without_submit(self):
        self.owner.cfg.terminal_linear_states = lambda: ['Canceled', 'Done']
        self.assertFalse(await self.settle())
        self.submit.assert_not_awaited()
        self.owner.cfg.linear_states.terminal = ['Done', 'done']
        self.owner.cfg.terminal_linear_states = lambda: ['Done', 'done']
        self.assertFalse(await self.settle())
        self.submit.assert_not_awaited()

    async def test_changed_identical_report_comment_does_not_rebind_original(self):
        self.submit_mode = 'lost'
        self.assertFalse(await self.settle())
        self.owner._publication_comments.return_value = [{'id': 'replacement', 'body': 'published report'}]
        self.receipt = self.make_receipt(self.submitted[0])
        self.issue.state = 'Done'
        self.assertFalse(await self.settle())
        self.owner._observe_terminal.assert_not_called()

    async def test_wrong_original_receipt_never_releases(self):
        self.submit_mode = 'lost'
        self.assertFalse(await self.settle())
        self.issue.state = 'Done'
        self.receipt = NativeTerminalReceipt('wrong', '0'*64, 'applied', '9'*64)
        self.assertFalse(await self.settle())
        self.owner._observe_terminal.assert_not_called()

    async def test_saved_complete_phase_can_reconcile_before_custody_release(self):
        self.owner.ledger.record_terminal.side_effect = OSError('fixture journal temporarily unavailable')
        self.assertFalse(await self.settle())
        self.assertEqual(self.record['phase'], 'complete')
        self.owner._observe_terminal.assert_not_called()
        self.owner.ledger.record_terminal.side_effect = None
        self.assertTrue(await self.settle())
        self.submit.assert_awaited_once()

    async def test_real_native_retirement_releases_only_after_owner_receipt(self):
        try:
            from stokowski.orchestrator import Orchestrator
        except ImportError:
            self.skipTest('requires retained native Core fixture')
        self.owner._consume_retry = Mock()
        self.owner._release_slot = Mock()
        self.owner._observe_terminal = Orchestrator._observe_terminal.__get__(self.owner)
        self.submit_mode = 'lost'
        self.assertFalse(await self.settle())
        self.assertIs(self.owner.running[self.issue.id], self.attempt)
        self.owner._release_slot.assert_not_called()
        self.issue.state = 'Done'
        self.receipt = self.make_receipt(self.submitted[0])
        self.assertTrue(await self.settle())
        self.assertNotIn(self.issue.id, self.owner.running)
        self.assertNotIn(self.issue.id, self.owner._tasks)
        self.assertNotIn(self.issue.id, self.owner.claimed)
        self.owner._release_slot.assert_called_once_with(self.issue.id)
        self.assertEqual(self.owner._terminal_observed[self.issue.id], {'state': 'Done', 'run': 1})

    async def test_cancelled_submit_retains_original_for_read_only_recovery(self):
        self.submit.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.settle()
        self.assertIn('native_terminal_original', self.record)
        self.assertFalse(await self.settle())
        self.submit.assert_awaited_once()
