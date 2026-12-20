import asyncio
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, current_thread
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.openai_quota_admission import CodexEvidence, CodexRoute, CodexWindow
from uif.stokowski_cloudflare.budget import BudgetRefused
from uif.stokowski_cloudflare.managed_codex import ManagedCodexBinding, PassiveCodexEvidence
from uif.stokowski_cloudflare.native import NativeTurnBinding, install_native_runner
from uif.stokowski_cloudflare.turn import Attempt


class NativeRunnerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.workspace = Path(work.name)
        (self.workspace/'fixture.txt').write_text('old')
        self.issue = SimpleNamespace(id='issue-uuid')
        self.original = AsyncMock(side_effect=AssertionError('Codex called'))
        self.runner = SimpleNamespace(run_turn=self.original)
        self.orchestrator = SimpleNamespace(run_turn=self.original)
        self.available = Mock(return_value=False)
        self.attempt = SimpleNamespace(turn_count=0, state_name='investigate')
        self.config = SimpleNamespace(permission_mode='default', turn_timeout_ms=5000)
        self.binding = NativeTurnBinding(
            self.issue.id, self.workspace, Attempt('OffMenu', 'author'),
            ('fixture.txt',), ('fixture.txt',), 'Scoped synthetic prompt')

    def install(self, mode, *, managed_codex=None):
        install_native_runner(self.runner, self.orchestrator, mode=mode, client=Mock(),
                              authorize_turn=lambda *_: self.binding,
                              codex_available=self.available,
                              active_projects=lambda: {'OffMenu'}, managed_codex=managed_codex)

    async def run_native(self):
        return await self.orchestrator.run_turn(
            'codex', self.config, None, 'Fix fixture', self.workspace, self.issue, self.attempt)

    async def test_common_entry_refuses_uncommissioned_morgan_before_authorization(self):
        authorize = Mock(side_effect=AssertionError('unexpected admission'))
        install_native_runner(self.runner, self.orchestrator, mode='both', client=Mock(),
                              authorize_turn=authorize, codex_available=self.available,
                              active_projects=lambda: {'OffMenu'})
        self.assertIs(self.runner.run_turn, self.orchestrator.run_turn)
        with self.assertRaisesRegex(ValueError, 'Unexpected runner'):
            await self.orchestrator.run_turn('morgan', self.config, None, 'fixture',
                                             self.workspace, self.issue, self.attempt)
        authorize.assert_not_called()
        self.original.assert_not_awaited()
        self.assertEqual(self.attempt.turn_count, 0)

    async def test_cloudflare_only_replaces_native_runner_and_skips_codex(self):
        self.install('cloudflare')

        def edit(client, binding, prompt, *, execute_tool, **kwargs):
            self.assertEqual(prompt, 'Scoped synthetic prompt')
            execute_tool('replace_text', {'path': 'fixture.txt', 'old': 'old',
                                          'replacement': 'new'}, 1)
            return 'Patch prepared'

        with patch('uif.stokowski_cloudflare.native.run_turn', side_effect=edit):
            result = await self.run_native()
        self.assertEqual((result.status, result.session_id, result.result_text),
                         ('succeeded', 'author', 'Patch prepared'))
        self.assertEqual((self.workspace/'fixture.txt').read_text(), 'new')
        self.available.assert_not_called()
        self.original.assert_not_awaited()

    async def test_review_requires_separate_readonly_binding(self):
        self.install('both')
        self.config.permission_mode = 'plan'
        self.attempt.state_name = 'independent-review'
        with self.assertRaisesRegex(ValueError, 'independent account binding'):
            await self.run_native()

        self.binding = NativeTurnBinding(
            self.issue.id, self.workspace, Attempt('OffMenu', 'review', 'author', 'UIF'),
            ('fixture.txt',), ())
        with patch('uif.stokowski_cloudflare.native.run_turn', return_value='Accepted') as run:
            result = await self.run_native()
        self.assertEqual((result.status, result.session_id), ('succeeded', 'review'))
        self.assertEqual(run.call_args.args[1].reviewer_project, 'UIF')
        self.original.assert_not_awaited()

    async def test_both_mode_uses_cloudflare_when_codex_is_unavailable(self):
        self.install('both')
        with patch('uif.stokowski_cloudflare.native.run_turn', return_value='Cloudflare result'):
            result = await self.run_native()
        self.assertEqual(result.result_text, 'Cloudflare result')
        self.available.assert_called_once_with(self.issue)
        self.original.assert_not_awaited()

    async def test_both_mode_uses_only_the_authorized_codex_runner_when_ready(self):
        self.available.return_value = True
        self.original.side_effect = None
        self.original.return_value = 'Codex result'
        self.install('both')
        with patch('uif.stokowski_cloudflare.native.run_turn') as cloudflare:
            self.assertEqual(await self.run_native(), 'Codex result')
        cloudflare.assert_not_called()
        self.assertEqual(self.original.call_args.args[3], 'Scoped synthetic prompt')

    async def test_codex_only_requires_managed_evidence_and_has_no_provider_fallback(self):
        @dataclass
        class Config:
            model: str = 'fixture-model'
            permission_mode: str = 'plan'
            turn_timeout_ms: int = 5000

        self.config = Config()
        self.binding = replace(self.binding, write_roots=(), allow_managed_codex=True)
        ready, original_clear = Mock(return_value=False), Mock(return_value=True)
        dispatch = AsyncMock(return_value='managed result')
        self.install('codex', managed_codex=(ready, dispatch, original_clear))

        with patch('uif.stokowski_cloudflare.native.run_turn') as workers_ai:
            with self.assertRaisesRegex(BudgetRefused, 'Managed Codex admission unavailable'):
                await self.run_native()
            dispatch.assert_not_awaited()
            ready.return_value = True
            self.assertEqual(await self.run_native(), 'managed result')
            dispatch.assert_awaited_once()
            self.binding = replace(self.binding, allow_managed_codex=False)
            with self.assertRaisesRegex(BudgetRefused, 'Managed Codex admission unavailable'):
                await self.run_native()
            workers_ai.assert_not_called()
            self.original.assert_not_awaited()

    async def test_managed_codex_selects_only_exact_passive_binding_and_keeps_one_original(self):
        now = datetime(2026, 11, 29, tzinfo=timezone.utc)
        route = CodexRoute('included-account', 'a'*64, 'fixture-model', ('primary',))
        window = CodexWindow('primary', 60, 100, 0, 5, now + timedelta(minutes=10))
        quota = CodexEvidence(route, now, now + timedelta(seconds=80), True, True, (window,))
        evidence = PassiveCodexEvidence('managed-cli-fixture-scope', quota)
        approved_environment = {'CODEX_HOME': '/protected-fixture'}

        async def native_sender(**kwargs):
            with self.assertRaisesRegex(BudgetRefused, 'native invocation is unavailable'):
                await kwargs['run_native'](environment=None)
            value = await kwargs['run_native'](environment=approved_environment)
            with self.assertRaisesRegex(BudgetRefused, 'native invocation is unavailable'):
                await kwargs['run_native'](environment=approved_environment)
            return value

        port = SimpleNamespace(read_passive=Mock(return_value=None),
            original_clear=Mock(return_value=True), dispatch_fenced=AsyncMock(side_effect=native_sender))
        self.original.side_effect = None
        self.original.return_value = 'native Codex'
        managed = ManagedCodexBinding(evidence.auth_scope_id, route, port)
        claim = SimpleNamespace(lease=SimpleNamespace(expires_at=now.timestamp() + 90))
        self.binding = replace(self.binding, write_roots=(), allow_managed_codex=True)
        @dataclass
        class Config:
            model: str = 'fixture-model'
            permission_mode: str = 'plan'
            turn_timeout_ms: int = 3_600_000

        self.config = Config()
        clock = Mock(return_value=now)

        async def dispatch(*, attempt_id, seconds, **kwargs):
            self.assertEqual(attempt_id, 'author')
            return await managed.dispatch(clock=clock, seconds=seconds, claim=claim, **kwargs)

        install_native_runner(self.runner, self.orchestrator, mode='cloudflare', client=Mock(),
            authorize_turn=lambda *_: self.binding, codex_available=self.available,
            active_projects=lambda: {'OffMenu'}, managed_codex=(
                lambda seconds, *, model, issue_id, attempt_id: managed.ready(
                    now, seconds, model=model) is not None,
                dispatch, managed.original_clear))
        with patch('uif.stokowski_cloudflare.native.run_turn', return_value='Cloudflare') as alternate:
            for unavailable in (None, replace(evidence, auth_scope_id='foreign-scope'),
                replace(evidence, quota=replace(quota, route=replace(route, credential_epoch='b'*64))),
                replace(evidence, quota=replace(quota, subscription_only=False)),
                replace(evidence, quota=replace(quota, windows=(replace(window, remaining_lower=20),)))):
                port.read_passive.return_value = unavailable
                self.assertEqual((await self.run_native()).result_text, 'Cloudflare')
            port.read_passive.return_value = evidence
            for wrong_model in ('other-model', None):
                self.config.model = wrong_model
                self.assertEqual((await self.run_native()).result_text, 'Cloudflare')
            self.config.model = route.model
            self.assertEqual(alternate.call_count, 7)
            port.dispatch_fenced.assert_not_awaited()

            port.original_clear.return_value = False
            port.read_passive.return_value = None
            with self.assertRaisesRegex(BudgetRefused, 'original requires reconciliation'):
                await self.run_native()
            self.assertEqual(alternate.call_count, 7)
            port.read_passive.return_value = evidence
            self.assertEqual(await self.orchestrator.run_turn('codex', self.config, None, 'Fix fixture',
                self.workspace, self.issue, self.attempt, env={'CODEX_HOME': '/ambient-fixture'}), 'native Codex')
            port.dispatch_fenced.assert_awaited_once()
            kwargs = port.dispatch_fenced.await_args.kwargs
            self.assertEqual((kwargs['claim'], kwargs['auth_scope_id'], kwargs['route']),
                (claim, evidence.auth_scope_id, route))
            self.assertEqual(kwargs['deadline'], now + timedelta(seconds=60))
            self.assertEqual(self.original.await_args.args[1].model, route.model)
            self.assertEqual(self.original.await_args.args[1].turn_timeout_ms, 60_000)
            self.assertEqual(self.config.turn_timeout_ms, 3_600_000)
            self.assertEqual(self.original.await_args.kwargs['env'], approved_environment)
            self.assertIsNot(self.original.await_args.kwargs['env'], approved_environment)
            self.assertEqual(self.original.await_args.args[3], 'Scoped synthetic prompt')

            async def expired_sender(**kwargs):
                clock.return_value = kwargs['deadline']
                return await kwargs['run_native'](environment=approved_environment)

            port.dispatch_fenced.side_effect = expired_sender
            with self.assertRaisesRegex(BudgetRefused, 'Managed Codex admission unavailable'):
                await self.run_native()
            clock.return_value = now

            port.dispatch_fenced.side_effect = TimeoutError('unknown fixture turn')
            with self.assertRaisesRegex(TimeoutError, 'unknown fixture turn'):
                await self.run_native()
            self.assertEqual(alternate.call_count, 7)
        self.original.assert_awaited_once()

    async def test_openrouter_selected_turn_reuses_native_entry_without_alternate(self):
        call = Mock(return_value='Selected OpenRouter result')
        self.binding = replace(self.binding, tracked_paths=(), write_roots=(),
            openrouter_text_turn=call, openrouter_model='baidu/ernie-5.5-flash-preview:free')
        self.config.permission_mode = 'plan'
        self.available.return_value = True
        self.install('both')
        with patch('uif.stokowski_cloudflare.native.run_turn') as alternate:
            result = await self.run_native()
            self.assertEqual((result.status, result.model, result.result_text),
                ('succeeded', self.binding.openrouter_model, 'Selected OpenRouter result'))
            call.side_effect = BudgetRefused('Original held')
            result = await self.run_native()
            self.assertEqual((result.status, result.error), ('failed', 'Original held'))
        alternate.assert_not_called()
        self.original.assert_not_awaited()

    async def test_hard_quota_selects_qualified_free_callback_on_common_turn(self):
        import test_provider_independence_conformance as pool

        rows = (pool.availability(pool.CODEX, classification='hard-quota'),
                pool.availability(pool.OPENROUTER_PAID), pool.availability(pool.OPENROUTER_FREE))
        decision = pool.choose(rows=rows)
        self.assertEqual(decision.route, pool.OPENROUTER_FREE)
        self.issue.id = pool.REQUEST.key.issue_id
        original = pool.REQUEST.operation_id
        callback = Mock(return_value='Exact free-route fixture result')
        self.binding = replace(self.binding, issue_id=self.issue.id,
            attempt=replace(self.binding.attempt, id=original), tracked_paths=(), write_roots=(),
            openrouter_text_turn=callback, openrouter_model=decision.route.model)
        self.config.permission_mode = 'plan'
        self.install('both')
        result = await self.run_native()
        self.assertEqual((result.session_id, result.status, result.result_text),
                         (original, 'succeeded', callback.return_value))
        callback.assert_called_once_with()
        self.original.assert_not_awaited()

    async def test_selected_openrouter_does_not_switch_to_ready_codex_or_skip_pending_original(self):
        openrouter = Mock(return_value='Selected OpenRouter result')
        self.binding = replace(self.binding, tracked_paths=(), write_roots=(),
            allow_managed_codex=True, openrouter_text_turn=openrouter,
            openrouter_model='baidu/ernie-5.5-flash-preview:free')
        self.config.permission_mode = 'plan'
        self.config.model = 'fixture-codex'
        ready = Mock(return_value=True)
        dispatch = AsyncMock()
        original_clear = Mock(return_value=True)
        self.install('both', managed_codex=(ready, dispatch, original_clear))
        with patch('uif.stokowski_cloudflare.native.run_turn') as alternate:
            result = await self.run_native()
            self.assertEqual((result.status, result.result_text),
                             ('succeeded', 'Selected OpenRouter result'))
            original_clear.return_value = False
            with self.assertRaisesRegex(BudgetRefused, 'original requires reconciliation'):
                await self.run_native()
            self.binding = replace(self.binding, allow_managed_codex=False)
            with self.assertRaisesRegex(BudgetRefused, 'original requires reconciliation'):
                await self.run_native()
            original_clear.assert_called_with(self.issue.id, self.binding.attempt.id)
        openrouter.assert_called_once_with()
        ready.assert_not_called()
        dispatch.assert_not_awaited()
        alternate.assert_not_called()
        self.original.assert_not_awaited()

    async def test_bare_cloudflare_report_keeps_its_fields_in_the_native_report_envelope(self):
        self.install('cloudflare')
        bare = '{"summary":"No source receipt","verdict":"blocked"}'
        with patch('uif.stokowski_cloudflare.native.run_turn', return_value=bare):
            result = await self.run_native()
        self.assertEqual(result.result_text, '```json\n' + bare + '\n```')

    async def test_restricted_turn_authorizes_only_its_actual_executor_and_original_result(self):
        loop = asyncio.get_running_loop()
        ready = asyncio.Event()
        release = Event()
        copied_marker = ContextVar('fixture-owner-marker')
        copied_marker.set('visible-in-child-context')
        entry = {}
        executions = []

        def prepare(run_once, require_turn_thread):
            self.assertIs(asyncio.current_task(), selected)
            self.assertEqual(self.attempt.turn_count, 0)

            def wrapped():
                require_turn_thread()
                executions.append(current_thread())
                run_once()
                with self.assertRaisesRegex(BudgetRefused, 'thread is unavailable'):
                    require_turn_thread()
                with self.assertRaisesRegex(BudgetRefused, 'already invoked'):
                    run_once()
                return 'Substituted result'

            entry['call'] = wrapped
            return wrapped

        self.binding = replace(self.binding, write_roots=(), prepare_turn_thread=prepare)
        self.available.return_value = True
        self.install('both')
        owner_thread = current_thread()

        def run(client, _attempt, prompt, *, tools, execute_tool, **kwargs):
            self.assertEqual(copied_marker.get(), 'visible-in-child-context')
            self.assertEqual((tools, execute_tool), ([], None))
            self.assertEqual(prompt, 'Scoped synthetic prompt')
            self.assertIsNot(current_thread(), owner_thread)
            self.assertIs(current_thread(), executions[0])
            loop.call_soon_threadsafe(ready.set)
            self.assertTrue(release.wait(2))
            return 'Original result'

        def substitute():
            self.assertEqual(copied_marker.get(), 'visible-in-child-context')
            with self.assertRaisesRegex(BudgetRefused, 'thread is unavailable'):
                entry['call']()

        async def copied_task():
            substitute()
            await asyncio.to_thread(substitute)

        with (patch('uif.stokowski_cloudflare.native.run_turn', side_effect=run) as original,
              patch('uif.stokowski_cloudflare.native.repository_tools') as local_tools):
            selected = asyncio.create_task(self.run_native())
            try:
                await asyncio.wait_for(ready.wait(), 2)
                await asyncio.create_task(copied_task())
            finally:
                release.set()
                result = await selected
            original.assert_called_once()
            local_tools.assert_not_called()
        self.assertEqual(len(executions), 1)
        self.assertEqual((result.status, result.result_text), ('succeeded', 'Original result'))
        self.available.assert_not_called()
        self.original.assert_not_awaited()
        await asyncio.to_thread(substitute)

    async def test_restricted_turn_drains_its_original_despite_repeated_cancellation(self):
        loop = asyncio.get_running_loop()
        ready = asyncio.Event()
        release = Event()
        gate = {}

        def prepare(run_once, require_turn_thread):
            def wrapped():
                require_turn_thread()
                try:
                    return run_once()
                finally:
                    gate['finished'] = True
            gate['validate'] = require_turn_thread
            return wrapped

        def run(*args, cancelled, **kwargs):
            gate['stop'] = cancelled
            loop.call_soon_threadsafe(ready.set)
            self.assertTrue(release.wait(2))
            with self.assertRaisesRegex(BudgetRefused, 'thread is unavailable'):
                gate['validate']()
            self.assertTrue(cancelled())
            return 'Drained result'

        self.binding = replace(self.binding, write_roots=(), prepare_turn_thread=prepare)
        self.install('cloudflare')
        with patch('uif.stokowski_cloudflare.native.run_turn', side_effect=run) as original:
            selected = asyncio.create_task(self.run_native())
            try:
                await asyncio.wait_for(ready.wait(), 2)
                selected.cancel('original cancellation')
                async with asyncio.timeout(2):
                    while not gate['stop']():
                        await asyncio.sleep(0)
                for message in ('second cancellation', 'third cancellation'):
                    selected.cancel(message)
                    done, pending = await asyncio.wait({selected}, timeout=.01)
                    self.assertEqual((done, pending), (set(), {selected}))
                    self.assertEqual(self.attempt.status, 'running')
                    self.assertFalse(gate.get('finished', False))
                    self.assertFalse(hasattr(self.attempt, 'completed_at'))
            finally:
                release.set()
                with self.assertRaises(asyncio.CancelledError) as cancel:
                    await selected
            original.assert_called_once()
        self.assertEqual(str(cancel.exception), 'original cancellation')
        self.assertTrue(gate['finished'])
        self.assertEqual(self.attempt.status, 'cancelled')
        self.assertIsNotNone(self.attempt.completed_at)
        self.assertFalse(hasattr(self.attempt, 'result_text'))

    async def test_restricted_turn_cannot_fall_back_to_local_write_tools(self):
        prepare = Mock()
        self.binding = replace(self.binding, prepare_turn_thread=prepare)
        self.install('cloudflare')
        with patch('uif.stokowski_cloudflare.native.repository_tools') as local_tools:
            with self.assertRaisesRegex(BudgetRefused, 'requires a remote source receiver'):
                await self.run_native()
            local_tools.assert_not_called()
        prepare.assert_not_called()
        self.assertEqual((self.workspace/'fixture.txt').read_text(), 'old')
