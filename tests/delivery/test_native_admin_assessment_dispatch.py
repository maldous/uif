"""Offline entry selector tests: never acquire a live claim or invoke a model."""
import asyncio
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import launcher
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding


class AdminAssessDispatchTest(unittest.IsolatedAsyncioTestCase):
    def setup_owner(self, *, active=True):
        self.issue = SimpleNamespace(id='authorized', identifier='UIF-1', state='Todo', scope='e' * 64)
        self.other = SimpleNamespace(id='unrelated', identifier='UIF-2', state='Todo', scope='f' * 64)
        self.record = {'project': 'UIF', 'scope_sha256': self.issue.scope, 'attempt': 'exact-assess',
                       'read_paths': [], 'write_roots': []}
        self.stage = SimpleNamespace(type='agent', runner='codex', session='fresh',
                                    permission_mode='plan', admission_review=True, hooks=None,
                                    publication=None)
        test = self

        class Owner:
            def __init__(self):
                self.project_name = 'UIF'
                self.paused = False
                self.pool = SimpleNamespace(is_paused=lambda _: self.paused)
                self._issue_current_state = {test.issue.id: 'investigate'}
                self._issue_state_runs = {}
                self._input_hold_repairs = {}
                self.retry_attempts = {}
                self.running = {}
                self._tasks = {}
                self._slot_held = {test.issue.id, test.other.id}
                self.claimed = set()
                self._pending_gates = {}
                self.worker_results = []

            async def _handle_retry(self, issue_id, expected=None):
                # The fixture simulates Native's side effect, not a retry
                # dispatch. Admin mode must not call it for held UIF rows.
                self.retry_attempts.pop(issue_id, None)
                self.claimed.discard(issue_id)

            def _is_eligible(self, issue, **kwargs):
                return issue.id not in self.claimed

            def _states_for(self, issue):
                return {'assess': test.stage}

            def _release_slot(self, issue_id):
                self._slot_held.discard(issue_id)

            def _dispatch(self, issue, attempt_num):
                stage = self._issue_current_state[issue.id]
                attempt = SimpleNamespace(state_name=stage)
                self.claimed.add(issue.id)
                self.running[issue.id] = attempt
                self._tasks[issue.id] = asyncio.create_task(self._run_worker(issue, attempt))
                return attempt

            async def _run_worker(self, issue, attempt):
                self.worker_results.append(attempt.state_name)
                # Simulate the configured-runner fallback after no roster is
                # given; the original legacy authorize callback must refuse.
                with test.assertRaisesRegex(launcher.BudgetRefused, 'requires the enrolled Assess roster'):
                    test.install.call_args.kwargs['authorize_turn'](issue, attempt, Path('/unused'))

        composition = self.composition = NativeComposition(SimpleNamespace(routes={}), '/unused')
        composition.managed_codex = object.__new__(StockCodexBinding)
        composition.assess_only_admission = Mock(
            side_effect=lambda project, issue, scope:
            self.record if (project, issue, scope) == ('UIF', self.issue.id, self.issue.scope) else None)
        composition.managed_codex_ready = Mock(side_effect=AssertionError('Unscoped capacity probe'))
        composition.current = Mock(return_value=object())
        composition.ordinary_admissions = Mock(return_value={})
        self.bound = []

        @contextmanager
        def bind(owner, issue, scope, record, *, stage):
            self.bound.append((owner, issue, scope, record, stage))
            yield

        composition.bind_dispatch = bind
        orchestration = SimpleNamespace(
            Orchestrator=Owner, MultiOrchestrator=type('Multi', (), {'start': AsyncMock()}),
            logger=Mock(), state_key=lambda s: s.lower())
        # An apparent static approval for a different issue must not widen
        # admission when operating in Assess-only mode.
        policy = dict(provider_mode='codex', projects=['UIF'], accounts=dict(zip(launcher.PROJECTS, (d * 32 for d in 'abcde'))),
                      admissions={self.other.id: {'assess': {
                          **self.record, 'scope_sha256': self.other.scope}}})
        scratch = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(launcher, '_protected_json', return_value=policy))
        self.install = self.enterContext(patch.object(launcher, 'install_native_runner'))
        launcher.configure(SimpleNamespace(), orchestration, SimpleNamespace(scope=lambda issue: issue.scope),
                           policy=Path('/unused'), database=Path(scratch) / 'budget.sqlite',
                           authority_lifecycle=composition, assess_only=active)
        return Owner()

    async def test_exact_admin_original_binds_and_reaches_normal_worker_without_legacy_fallback(self):
        owner = self.setup_owner()
        self.assertTrue(owner._is_eligible(self.issue))
        self.assertFalse(owner._is_eligible(self.other))
        self.assertIsNone(owner._dispatch(self.other))
        attempt = owner._dispatch(self.issue)
        self.assertEqual(attempt.state_name, 'assess')
        self.assertEqual(self.bound, [(owner, self.issue, self.issue.scope, self.record, 'assess')])
        await owner._tasks[self.issue.id]
        self.assertEqual(owner.worker_results, ['assess'])
        self.composition.managed_codex_ready.assert_not_called()

    def test_does_not_override_pool_pause_retry_or_other_workflow_stage(self):
        owner = self.setup_owner()
        owner.paused = True
        self.assertIsNone(owner._dispatch(self.issue))
        owner.paused = False
        owner._slot_held.add(self.issue.id)
        self.assertIsNone(owner._dispatch(self.issue, 1))
        owner._slot_held.add(self.issue.id)
        owner._issue_current_state[self.issue.id] = 'independent-review'
        self.assertFalse(owner._is_eligible(self.issue))
        self.assertIsNone(owner._dispatch(self.issue))
        self.assertEqual(self.bound, [])

    def test_no_binding_without_slot_or_for_writable_record(self):
        owner = self.setup_owner()
        owner._slot_held.clear()
        self.assertIsNone(owner._dispatch(self.issue))
        owner._slot_held.add(self.issue.id)
        self.record['write_roots'] = ['src']
        self.assertFalse(owner._is_eligible(self.issue))
        self.assertIsNone(owner._dispatch(self.issue))
        self.assertEqual(self.bound, [])

    def test_missing_authority_or_scope_change_cannot_select_or_bind(self):
        owner = self.setup_owner()
        self.composition.assess_only_admission.side_effect = Hold('not current')
        self.assertFalse(owner._is_eligible(self.issue))
        self.assertIsNone(owner._dispatch(self.issue))
        self.assertEqual(self.bound, [])

    async def test_admin_mode_leaves_the_original_retry_and_claim_in_place(self):
        owner = self.setup_owner()
        marker = object()
        owner.retry_attempts[self.other.id] = marker
        owner.claimed.add(self.other.id)
        await owner._handle_retry(self.other.id, marker)
        self.assertIs(owner.retry_attempts[self.other.id], marker)
        self.assertIn(self.other.id, owner.claimed)
        self.assertFalse(owner._is_eligible(self.other, retry_entry=marker))

    async def test_default_does_not_use_the_new_authorized_selector(self):
        owner = self.setup_owner(active=False)
        self.assertIsNone(owner._dispatch(self.issue))
        self.composition.assess_only_admission.assert_not_called()
        self.assertEqual(self.bound, [])
        owner.retry_attempts[self.other.id] = marker = object()
        await owner._handle_retry(self.other.id, marker)
        self.assertNotIn(self.other.id, owner.retry_attempts)
