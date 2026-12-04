from pathlib import Path
from dataclasses import replace
from importlib.util import find_spec
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, patch

from uif.native_model_adapter import (
    ModelResult, OpenCodeProcess, OpenCodeTransport, TurnKey, Unavailable,
    UnconfirmedTurn, run_native_turn, run_selected_turn,
)


class NativeModelAdapterTests(IsolatedAsyncioTestCase):
    turn = TurnKey('fixture-issue', 'investigate', 2, 0, 'fixture-original', 'codex', 'fixture-model')

    async def test_unavailable_never_invokes_transport(self):
        invoke = AsyncMock()
        for selected in (None, ('claude', self.turn.model), ('codex', 'different')):
            with self.assertRaises(Unavailable):
                await run_selected_turn(self.turn, selected=selected, invoke=invoke)
        invoke.assert_not_awaited()

    async def test_exact_terminal_result(self):
        result = ModelResult(self.turn, 'session', 'model output')
        for field, value in dict(issue_id='other', stage='assess', run=1, attempt=1,
                                 invocation='earlier', runner='claude', model='other').items():
            with self.subTest(field=field), self.assertRaises(UnconfirmedTurn):
                await self.dispatch(AsyncMock(return_value=replace(
                    result, turn=replace(self.turn, **{field: value}))))
        for invalid in (None, replace(result, session_id=''), replace(result, text=' ')):
            with self.assertRaises(UnconfirmedTurn):
                await self.dispatch(AsyncMock(return_value=invalid))

    async def dispatch(self, invoke):
        return await run_selected_turn(self.turn, selected=('codex', 'fixture-model'), invoke=invoke)

    async def test_lost_reply_isolated(self):
        failed = AsyncMock(side_effect=TimeoutError())
        with self.assertRaises(UnconfirmedTurn):
            await self.dispatch(failed)
        failed.assert_awaited_once_with(self.turn)
        result = ModelResult(self.turn, 'confirmed', 'output')
        self.assertEqual(await self.dispatch(AsyncMock(return_value=result)), result)

    @skipUnless(find_spec("stokowski"), "requires retained native Stokowski package")
    async def test_retained_native_entry(self):
        from stokowski import runner
        from stokowski.models import RunAttempt
        for name, port in [('codex', 'run_codex_turn'), ('claude', 'run_agent_turn')]:
            turn = replace(self.turn, runner=name)
            attempt = RunAttempt(turn.issue_id, 'FIX-1', attempt=turn.attempt)
            async def complete(**kwargs):
                self.assertIs(kwargs['attempt'], attempt)
                attempt.status, attempt.session_id, attempt.result_text = 'succeeded', 'fixture', 'done'
                return attempt

            with patch.object(runner, port, side_effect=complete) as client:
                cfg = SimpleNamespace(model=turn.model, permission_mode='plan',
                                      turn_timeout_ms=1000, stall_timeout_ms=1000)
                attempt.state_name = turn.stage
                kwargs = dict(selected=(name, turn.model), claude_cfg=cfg, hooks_cfg=None,
                              prompt='fixture', workspace_path=None, attempt=attempt,
                              issue=SimpleNamespace(id=turn.issue_id, identifier='FIX-1'))
                result = await run_native_turn(turn, **kwargs)
                with self.assertRaises(Unavailable):
                    await run_native_turn(turn, **kwargs)
                self.assertEqual(result, ModelResult(turn, 'fixture', 'done'))
                client.assert_awaited_once()


class OpenCodeFixtureTests(IsolatedAsyncioTestCase):
    def setUp(self):
        from datetime import UTC, datetime, timedelta
        from uif.opencode_admission import FreeEvidence, Route

        self.now = datetime(2026, 12, 2, tzinfo=UTC)
        self.route = Route('openrouter', 'fixture/model:free', 'a' * 64,
                           'fixture-account', 'fixture-upstream')
        self.evidence = FreeEvidence(self.route, self.now, self.now + timedelta(seconds=30),
                                     True, True)
        self.turn = TurnKey('fixture-issue', 'investigate', 2, 0, 'fixture-original',
                            'opencode', self.route.model)

    async def call(self, reply, **overrides):
        from uif.native_model_adapter import run_opencode_fixture_turn

        kwargs = dict(original=self.turn, selected=('opencode', self.turn.model),
                      route=self.route, evidence=self.evidence, now=self.now,
                      observed_binary_sha256=self.route.binary_sha256, prompt='fixture',
                      max_output_tokens=80, fixture_reply=reply)
        return await run_opencode_fixture_turn(self.turn, **(kwargs | overrides))

    async def test_pinned_free_openrouter_request_and_result(self):
        result = ModelResult(self.turn, 'fixture-session', 'fixture result')
        reply = AsyncMock(return_value=result)
        self.assertEqual(await self.call(reply), result)
        reply.assert_awaited_once_with(self.turn, {
            'model': self.turn.model, 'messages': [{'role': 'user', 'content': 'fixture'}],
            'stream': False, 'max_completion_tokens': 80, 'provider': {
                'allow_fallbacks': False, 'only': ['fixture-upstream'],
                'require_parameters': True,
                'max_price': {'prompt': 0, 'completion': 0, 'request': 0},
            },
        })

    async def test_qualified_groq_uses_only_exact_model(self):
        route = replace(self.route, provider='groq', model='fixture-model', upstream=None)
        self.turn = replace(self.turn, model=route.model)
        result = ModelResult(self.turn, 'fixture-session', 'fixture result')
        reply = AsyncMock(return_value=result)
        self.assertEqual(await self.call(reply, route=route,
                                        evidence=replace(self.evidence, route=route)), result)
        reply.assert_awaited_once_with(self.turn, {
            'model': route.model, 'messages': [{'role': 'user', 'content': 'fixture'}],
            'stream': False, 'max_completion_tokens': 80,
        })

    async def test_mismatches_never_reach_fixture(self):
        paid = replace(self.route, model='fixture/paid')
        for overrides in (
            {'original': replace(self.turn, invocation='earlier')},
            {'original': replace(self.turn, run=1)},
            {'selected': ('codex', self.turn.model)},
            {'now': self.evidence.expires_at},
            {'route': paid, 'evidence': replace(self.evidence, route=paid)},
            {'evidence': replace(self.evidence, free_only=False)},
            {'evidence': replace(self.evidence, no_paid_fallback=False)},
            {'evidence': replace(self.evidence, route=replace(self.route, account='other'))},
            {'observed_binary_sha256': 'b' * 64},
        ):
            with self.subTest(overrides=overrides):
                reply = AsyncMock()
                with self.assertRaises(Unavailable):
                    await self.call(reply, **overrides)
                reply.assert_not_awaited()

    async def test_wrong_or_missing_terminal_receipt_never_retries(self):
        result = ModelResult(self.turn, 'fixture-session', 'fixture result')
        invalid = [replace(result, session_id='')]
        for field, value in dict(issue_id='other', stage='assess', run=1,
                                 invocation='earlier', model='other').items():
            invalid.append(replace(result, turn=replace(self.turn, **{field: value})))
        for kwargs in ([{'return_value': item} for item in invalid]
                       + [{'side_effect': item} for item in (
                           TimeoutError(), RuntimeError('fixture: 402'), RuntimeError('fixture: 429'),
                       )]):
            with self.subTest(kwargs=kwargs):
                reply = AsyncMock(**kwargs)
                with self.assertRaises(UnconfirmedTurn):
                    await self.call(reply)
                self.assertEqual(reply.await_count, 1)


class OpenCodeTransportTests(IsolatedAsyncioTestCase):
    def setUp(self):
        from datetime import UTC, datetime, timedelta
        from uif.opencode_admission import FreeEvidence, Route

        self.now = datetime(2026, 12, 2, tzinfo=UTC)
        self.route = Route('openrouter', 'fixture/model:free', 'a' * 64,
                           'fixture-account', 'fixture-upstream')
        self.evidence = FreeEvidence(self.route, self.now, self.now + timedelta(seconds=30),
                                     True, True)
        self.turn = TurnKey('fixture-issue', 'investigate', 2, 0, 'fixture-original',
                            'opencode', self.route.model)
        self.transport = OpenCodeTransport(
            executable='/opt/opencode/bin/opencode', binary_sha256='a' * 64,
            configuration_sha256='b' * 64, provider='openrouter',
            model=self.route.model,
            endpoint='https://openrouter.ai/api/v1/chat/completions',
            timeout_seconds=60, provider_id='free-router-fixture',
            account=self.route.account, max_output_tokens=80,
        )

    @staticmethod
    def event(kind, part_type, message, *, session="ses_fixture", **fields):
        return {"type": kind, "sessionID": session, "part": {
            "type": part_type, "sessionID": session, "messageID": message, **fields,
        }}

    @staticmethod
    def process_receipt(events):
        import json

        return OpenCodeProcess(True, 0, "\n".join(json.dumps(event) for event in events))

    def receipt(self, *, session="ses_fixture", text="exact output", reason="stop", cost=0):
        event = self.event
        events = (
            event("step_start", "step-start", "first", session=session),
            event("text", "text", "first", session=session, text=text),
            event("step_finish", "step-finish", "first", session=session, reason=reason),
        )
        if cost is not None:
            events[-1]["part"]["cost"] = cost
        return self.process_receipt(events)

    def tool_steps(self):
        # Shapes and ordering captured from installed v2.3.2 against the
        # network-isolated synthetic edit fixture, not from provider API wire.
        event = self.event
        return [
            event("step_start", "step-start", "first"),
            event("tool_use", "tool", "first", partID="prt_edit", id="call_edit", tool="edit",
                  state={"status": "completed", "input": {"path": "tool-marker.txt"},
                         "output": "synthetic output"}),
            event("step_finish", "step-finish", "first", reason="tool-calls", cost=0),
            event("step_start", "step-start", "second"),
            event("text", "text", "second", text="final result"),
            event("step_finish", "step-finish", "second", reason="stop", cost=0),
        ]

    async def test_confirmed_tool_steps_return_only_final_response(self):
        events = self.tool_steps()
        events.insert(1, self.event("text", "text", "first", text="preliminary tool preamble"))
        execute = AsyncMock(return_value=self.process_receipt(events))
        self.assertEqual((await self.call(execute, permission_mode="auto")).text, "final result")
        execute.assert_awaited_once()

    async def test_malformed_or_uncertain_tool_steps_never_retry(self):
        from copy import deepcopy

        cases = {}
        for name, index, field, value in (
            ("failed tool", 1, "state", {"status": "error", "error": "fixture"}),
            ("unfinished tool", 1, "state", {"status": "running", "input": {}}),
            ("mixed message", 1, "messageID", "wrong"),
            ("early stop", 2, "reason", "stop"),
            ("billed intermediate step", 2, "cost", 1),
            ("billed terminal step", 5, "cost", 1),
            ("reused message", 3, "messageID", "first"),
            ("bad finish", 5, "reason", "length"),
        ):
            events = self.tool_steps()
            events[index]["part"][field] = value
            cases[name] = events
        events = self.tool_steps()
        events[1]["sessionID"] = "other_session"
        cases["mixed session"] = events
        events = self.tool_steps()
        cases["duplicate tool"] = events[:2] + [deepcopy(events[1])] + events[2:]
        cases["tool finish without confirmed tool"] = events[:1] + events[2:]
        cases["missing terminal stop"] = events[:-1]
        cases["post terminal part"] = events + [deepcopy(events[4])]
        cases["terminal error amid continuation"] = events[:3] + [
            {"type": "error", "sessionID": "ses_fixture", "error": {"type": "provider.internal"}},
        ] + events[3:]
        events = self.tool_steps()
        del events[2]["part"]["cost"]
        cases["missing tool step cost"] = events

        for name, events in cases.items():
            with self.subTest(name=name):
                execute = AsyncMock(return_value=self.process_receipt(events))
                with self.assertRaises(UnconfirmedTurn):
                    await self.call(execute, permission_mode="auto")
                execute.assert_awaited_once()

    async def test_free_route_requires_zero_cost_and_respects_plan_tool_mode(self):
        for receipt, message in (
            (self.receipt(cost=None), "exact zero step cost"),
            (self.process_receipt(self.tool_steps()), "native stage permissions"),
        ):
            execute = AsyncMock(return_value=receipt)
            with self.assertRaises(UnconfirmedTurn) as raised:
                await self.call(execute, permission_mode="plan")
            self.assertIn(message, str(raised.exception.__cause__))
            execute.assert_awaited_once()

    async def call(self, execute, **overrides):
        from uif.native_model_adapter import run_opencode_turn

        kwargs = dict(original=self.turn, selected=('opencode', self.turn.model),
                      route=self.route, evidence=self.evidence, now=self.now,
                      observed_binary_sha256=self.route.binary_sha256,
                      observed_configuration_sha256=self.transport.configuration_sha256,
                      prompt='fixture', permission_mode='plan', workspace=Path('/tmp/native-fixture'),
                      max_output_tokens=80, transport=self.transport, execute=execute)
        return await run_opencode_turn(self.turn, **(kwargs | overrides))

    async def test_exact_structured_command_and_correlated_terminal_result(self):
        execute = AsyncMock(return_value=self.receipt())
        result = await self.call(execute)
        self.assertEqual(result, ModelResult(self.turn, 'ses_fixture', 'exact output'))
        command = execute.await_args.args[0]
        self.assertEqual(command.argv, (
            '/opt/opencode/bin/opencode', '--standalone', 'run', '--format', 'json',
            '--model', 'free-router-fixture/fixture/model:free', '--agent', 'uif-plan', '--title',
            'UIF native turn', '--archived', '--', 'fixture',
        ))
        self.assertEqual((command.provider, command.model, command.endpoint,
                          command.timeout_seconds), (
            'openrouter', 'fixture/model:free',
            'https://openrouter.ai/api/v1/chat/completions', 60,
        ))
        self.assertEqual(command.configuration_sha256, 'b' * 64)
        self.assertEqual(command.binary_sha256, 'a' * 64)
        self.assertEqual(command.permission_mode, 'plan')
        self.assertEqual(command.workspace, Path('/tmp/native-fixture'))

        self.assertEqual(command.account, self.route.account)
        self.assertEqual(command.max_output_tokens, 80)
        self.assertNotIn('--auto', command.argv)
        self.assertNotIn('--continue', command.argv)
        self.assertNotIn('--file', command.argv)

    async def test_writable_agent_requires_exact_supported_native_mode(self):
        execute = AsyncMock(return_value=self.receipt())
        for mode in ('auto', 'workspace-write'):
            await self.call(execute, permission_mode=mode)
            command = execute.await_args.args[0]
            self.assertEqual(command.argv[7:9], ('--agent', 'uif-workspace'))
            self.assertEqual(command.permission_mode, mode)
        execute.reset_mock()
        for mode in ('allowedTools', 'build', 'unknown'):
            with self.assertRaises(Unavailable):
                await self.call(execute, permission_mode=mode)
        execute.assert_not_awaited()

    async def test_preserves_a_stricter_configured_bound_and_literal_prompt(self):
        execute = AsyncMock(return_value=self.receipt())
        transport = replace(self.transport, max_output_tokens=40)
        prompt = '--model=other/paid-model'
        await self.call(execute, transport=transport, prompt=prompt)
        command = execute.await_args.args[0]
        self.assertEqual(command.argv[-2:], ('--', prompt))
        self.assertEqual(command.max_output_tokens, 40)

    async def test_stock_console_uses_its_exact_dynamic_catalogue_identity(self):
        from datetime import timedelta
        from uif.opencode_admission import Route, StockConsoleEvidence, StockConsoleProfile
        from uif.native_model_adapter import OpenCodeOriginalSelection

        route = Route('opencode', 'dynamic-console-free-2026', 'a' * 64,
                      'signed-out-console')
        self.turn = replace(self.turn, model=route.model)
        evidence = StockConsoleEvidence(
            route, StockConsoleProfile(route.account, route.binary_sha256, 'b' * 64,
                                       'c' * 64, 'signed-out', 'stock-opencode-console'),
            self.now, self.now + timedelta(seconds=30), 'opencode', route.model,
            'active', 'zero', 'available', 'free-only', 'disabled',
        )
        transport = replace(self.transport, provider='opencode', model=route.model,
                            provider_id='opencode', account=route.account,
                            endpoint='https://opencode.ai/inference/openai/v1/chat/completions')
        original_selection = OpenCodeOriginalSelection('opencode', route.account, route.model, 'b' * 64)
        execute = AsyncMock(return_value=self.receipt(cost=0))
        await self.call(execute, route=route, evidence=evidence, transport=transport,
                        original_selection=original_selection)
        command = execute.await_args.args[0]
        self.assertEqual(command.argv[5:7], ('--model', 'opencode/dynamic-console-free-2026'))
        self.assertEqual(command.endpoint, 'https://opencode.ai/inference/openai/v1/chat/completions')

    async def test_console_provider_id_cannot_be_rebound_to_another_backend(self):
        from datetime import timedelta
        from uif.opencode_admission import Route, StockConsoleEvidence, StockConsoleProfile
        from uif.native_model_adapter import OpenCodeOriginalSelection

        route = Route('opencode', 'dynamic-console-free-2026', 'a' * 64,
                      'signed-out-console')
        self.turn = replace(self.turn, model=route.model)
        evidence = StockConsoleEvidence(
            route, StockConsoleProfile(route.account, route.binary_sha256, 'b' * 64,
                                       'c' * 64, 'signed-out', 'stock-opencode-console'),
            self.now, self.now + timedelta(seconds=30), 'opencode', route.model,
            'active', 'zero', 'available', 'free-only', 'disabled',
        )
        transport = replace(self.transport, provider='opencode', model=route.model,
                            provider_id='other-console', account=route.account,
                            endpoint='https://opencode.ai/inference/openai/v1/chat/completions')
        execute = AsyncMock()
        with self.assertRaises(Unavailable):
            await self.call(execute, route=route, evidence=evidence, transport=transport,
                            original_selection=OpenCodeOriginalSelection(
                                'opencode', route.account, route.model, 'b' * 64))
        execute.assert_not_awaited()

    async def test_console_original_route_and_exact_zero_cost_are_required(self):
        from datetime import timedelta
        from uif.opencode_admission import Route, StockConsoleEvidence, StockConsoleProfile
        from uif.native_model_adapter import OpenCodeOriginalSelection

        route = Route('opencode', 'same-model', 'a' * 64, 'signed-out-console')
        self.turn = replace(self.turn, model=route.model)
        evidence = StockConsoleEvidence(
            route, StockConsoleProfile(route.account, route.binary_sha256, 'b' * 64,
                                       'c' * 64, 'signed-out', 'stock-opencode-console'),
            self.now, self.now + timedelta(seconds=30), 'opencode', route.model,
            'active', 'zero', 'available', 'free-only', 'disabled',
        )
        transport = replace(self.transport, provider='opencode', model=route.model,
                            provider_id='opencode', account=route.account,
                            endpoint='https://opencode.ai/inference/openai/v1/chat/completions')
        wrong_route = OpenCodeOriginalSelection('groq', route.account, route.model, 'b' * 64)
        for selection, receipt in ((None, self.receipt(cost=0)),
                                   (wrong_route, self.receipt(cost=0)),
                                   (OpenCodeOriginalSelection('opencode', route.account, route.model, 'b' * 64),
                                    self.receipt(cost=None)),
                                   (OpenCodeOriginalSelection('opencode', route.account, route.model, 'b' * 64),
                                    self.receipt(cost=.25))):
            execute = AsyncMock(return_value=receipt)
            with self.subTest(selection=selection, receipt=receipt), self.assertRaises(
                    Unavailable if selection in (None, wrong_route) else UnconfirmedTurn):
                await self.call(execute, route=route, evidence=evidence, transport=transport,
                                original_selection=selection)
            if selection in (None, wrong_route):
                execute.assert_not_awaited()
            else:
                execute.assert_awaited_once()

        tiny = OpenCodeProcess(True, 0, self.receipt(cost=0).stdout.replace(
            '"cost": 0', '"cost": 1e-400'))
        execute = AsyncMock(return_value=tiny)
        with self.assertRaises(UnconfirmedTurn):
            await self.call(execute, route=route, evidence=evidence, transport=transport,
                            original_selection=OpenCodeOriginalSelection(
                                'opencode', route.account, route.model, 'b' * 64))
        execute.assert_awaited_once()

    async def test_supplied_console_selection_cannot_flip_to_groq_with_same_turn_key(self):
        from datetime import timedelta
        from uif.opencode_admission import FreeEvidence, Route
        from uif.native_model_adapter import OpenCodeOriginalSelection

        route = Route('groq', 'same-model', 'a' * 64, 'groq-free-org')
        self.turn = replace(self.turn, model=route.model)
        evidence = FreeEvidence(route, self.now, self.now + timedelta(seconds=30), True, True)
        transport = replace(self.transport, provider='groq', model=route.model,
                            provider_id='configured-groq', account=route.account,
                            endpoint='https://api.groq.com/openai/v1/chat/completions')
        execute = AsyncMock()
        with self.assertRaises(Unavailable):
            await self.call(execute, route=route, evidence=evidence, transport=transport,
                            original_selection=OpenCodeOriginalSelection(
                                'opencode', 'signed-out-console', route.model, 'b' * 64))
        execute.assert_not_awaited()

    async def test_pre_send_denial_is_unavailable_and_never_retries(self):
        execute = AsyncMock(return_value=OpenCodeProcess(False, None, ''))
        with self.assertRaises(Unavailable):
            await self.call(execute)
        execute.assert_awaited_once()

    async def test_malformed_start_marker_is_uncertain_not_pre_send_denial(self):
        for started in (None, 0, '', 'false'):
            with self.subTest(started=started):
                execute = AsyncMock(return_value=OpenCodeProcess(started, None, ''))
                with self.assertRaises(UnconfirmedTurn):
                    await self.call(execute)
                execute.assert_awaited_once()

    async def test_started_nonterminal_or_cross_session_result_is_uncertain(self):
        import json
        cross = OpenCodeProcess(True, 0, '\n'.join(json.dumps(event) for event in (
            {'type': 'text', 'sessionID': 'ses_a',
             'part': {'type': 'text', 'sessionID': 'ses_a', 'text': 'output'}},
            {'type': 'step_finish', 'sessionID': 'ses_b',
             'part': {'type': 'step-finish', 'sessionID': 'ses_b', 'reason': 'stop'}},
        )))
        for receipt in (OpenCodeProcess(True, 1, ''), self.receipt(reason='error'), cross):
            with self.subTest(receipt=receipt):
                execute = AsyncMock(return_value=receipt)
                with self.assertRaises(UnconfirmedTurn):
                    await self.call(execute)
                execute.assert_awaited_once()

    async def test_drift_or_auxiliary_configuration_never_starts(self):
        execute = AsyncMock()
        for overrides in (
            {'transport': replace(self.transport, model='other')},
            {'transport': replace(self.transport, endpoint='https://example.invalid/v1')},
            {'transport': replace(self.transport, auxiliary_models=('other',))},
            {'transport': replace(self.transport, binary_sha256='c' * 64)},
            {'observed_configuration_sha256': 'c' * 64},
            {'transport': replace(self.transport, provider_id='openrouter')},
            {'transport': replace(self.transport, provider_id='openrouter/fixture')},
            {'transport': replace(self.transport, account='other-account')},
            {'transport': replace(self.transport, max_output_tokens=True)},
            {'transport': replace(self.transport, max_output_tokens=81)},
            {'max_output_tokens': 79},
            {'original': replace(self.turn, attempt=1)},
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaises(Unavailable):
                    await self.call(execute, **overrides)
                execute.assert_not_awaited()
