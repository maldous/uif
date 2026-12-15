import asyncio
import json
from contextlib import contextmanager
from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import ANY, AsyncMock, Mock, patch

from uif.effect_authority import Scope, SourcePin
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.budget import BudgetRefused
from uif.stokowski_cloudflare.launcher import configure
from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission


class ScopedAuthorLauncherTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path("/var/lib/uif/scoped-workspaces")
        self.key = LinearKey(*(f"00000000-0000-4000-8000-{i:012}" for i in range(1, 4)))
        self.issue = SimpleNamespace(id=self.key.issue_id, identifier="UIF-3", state="In Progress", blocked_by=[])
        assignment = NativeAssignment(
            Scope("1447590493", self.key), SourcePin("maldous/uif", "develop", "a"*40, "b"*40, "c"*40),
            "d"*64, "e"*64, 4, ("author-attempt",), expected_grant_sha256="f"*64)
        self.author = WritableNativeAuthorAdmission("UIF", "UIF-3", assignment,
                     self.root / "UIF-3", (2, 4), ("src/owned.py",), "9"*64)
        self.admit = Mock(return_value=self.author)
        self.terminal = AsyncMock()
        self.continuation = self.terminal
        self.events = []
        self.publication = SimpleNamespace(scope=lambda issue: assignment.scope_sha256)
        remote = SimpleNamespace(routes={})
        self.lifecycle = NativeComposition(remote, '/unused', managed_codex=None)
        self.lifecycle.managed_codex = object()
        self.lifecycle.assess_only_admission = Mock(return_value=None)
        self.lifecycle.ordinary_admissions = Mock(return_value={})
        self.lifecycle.selected = Mock(return_value=False)
        self.lifecycle.current = Mock(return_value=None)

        @contextmanager
        def bind(owner, issue, decision):
            self.assertIs(decision, self.author)
            self.events.append("enrolled-binding")
            self.lifecycle.current.return_value = object()
            yield

        self.bind = Mock(side_effect=bind)
        test = self

        class Owner:
            project_name = "UIF"
            pool = SimpleNamespace(is_paused=lambda _: False)
            cfg = SimpleNamespace(
                linear_states=SimpleNamespace(active="In Progress"),
                hooks=SimpleNamespace(before_run=None),
                terminal_linear_states=lambda: ["Done"],
                workspace=SimpleNamespace(resolved_root=lambda: test.root))
            _release_slot = Mock()
            _announce_state = AsyncMock()
            _publish_run_report = AsyncMock()
            _on_worker_exit = AsyncMock()
            _resume_settlement = AsyncMock()
            _save_settlement = Mock()
            _handle_retry = AsyncMock()

            def __init__(self):
                self.running = {}
                self._tasks = {}
                self._pending_gates = {}
                self._issue_current_state = {}
                self._issue_state_runs = {}
                self.retry_attempts = {}
                self._input_hold_repairs = {}
                self._slot_held = {test.issue.id}

            def _is_eligible(self, issue, **kwargs):
                return issue.id == test.issue.id and issue.state in {"In Progress", "Todo"}

            def _states_for(self, issue):
                return {"investigate": SimpleNamespace(
                    type="agent", permission_mode="plan", hooks=None, session="fresh",
                    publication=None, runner="codex"),
                    "assess": SimpleNamespace(type="agent", permission_mode="plan",
                    hooks=None, session="fresh", publication=None, runner="codex", admission_review=True)}

            def _dispatch(self, issue, attempt_num):
                test.events.append("native-dispatch")
                attempt = SimpleNamespace(state_name=self._issue_current_state[issue.id])
                self.running[issue.id] = attempt
                self._tasks[issue.id] = asyncio.create_task(self._run_worker(issue, attempt))
                return "registered"

            async def _run_worker(self, issue, attempt):
                test.events.append(attempt.state_name)
                if attempt.state_name == "investigate":
                    attempt.settlement_record = {"state": "investigate", "issue_id": issue.id,
                        "scope_sha256": assignment.scope_sha256}
                    self._save_settlement(issue, attempt.settlement_record)
                    with test.assertRaises(BudgetRefused):
                        test.authorize(issue, attempt, test.author.workspace)
                await self._announce_state(issue, attempt.state_name, 1)
                await self._publish_run_report(issue, attempt, test.author.workspace, attempt.state_name)
                await self._on_worker_exit(issue, attempt)

        self.cfg = dict(provider_mode="codex", accounts=dict(zip(
            ('UIF', 'OffMenu', 'ANQR', 'CIX', 'CQ'), (x * 32 for x in 'abcde'))),
            projects=["UIF"], admissions={})
        self.orchestration = SimpleNamespace(Orchestrator=Owner,
            MultiOrchestrator=type("Multi", (), {"start": AsyncMock()}), logger=Mock(), state_key=str.lower)
        self.defaults = (Owner._announce_state, Owner._publish_run_report, Owner._on_worker_exit,
                         Owner._resume_settlement)
        self.owner = Owner()

    def mount(self, *, enable_author=True, assess_only=True, enable_continuation=True,
              allow_assess_admission=False, owners_ready=True):
        protected = patch("uif.stokowski_cloudflare.launcher._protected_json", return_value=self.cfg)
        protected.start()
        self.addCleanup(protected.stop)
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        author_ports = dict(author_admission=self.admit, bind_author_dispatch=self.bind,
                            settle_author_dispatch=self.terminal) if enable_author else {}
        if enable_author and not assess_only and enable_continuation:
            author_ports['continue_author_dispatch'] = self.continuation
            author_ports['normal_delivery_ready'] = lambda project, issue_id, scope: (
                owners_ready and project == 'UIF' and issue_id == self.issue.id
                and scope == self.author.assignment.scope_sha256)
        with patch("uif.stokowski_cloudflare.launcher.install_native_runner") as runner:
            configure(SimpleNamespace(), self.orchestration, self.publication,
                      policy=Path("/unused"), database=Path(scratch.name)/"fixture.sqlite",
                      authority_lifecycle=self.lifecycle, assess_only=assess_only,
                      allow_assess_admission=allow_assess_admission, **author_ports)
        return runner.call_args.kwargs["authorize_turn"]

    async def test_normal_todo_uses_exact_author_binding_with_codex_unavailable(self):
        self.lifecycle.managed_codex = None
        self.issue.state = "Todo"
        native_states = self.owner._states_for

        def provider_neutral_states(issue):
            states = native_states(issue)
            states["investigate"].runner = "configured"
            states["investigate"].permission_mode = "workspace-write"
            return states

        self.owner._states_for = provider_neutral_states
        self.authorize = self.mount(assess_only=False)
        self.assertTrue(self.owner._is_eligible(self.issue))
        self.assertEqual(self.owner._dispatch(self.issue), "registered")
        await self.owner._tasks[self.issue.id]
        self.assertEqual(self.events, ["enrolled-binding", "native-dispatch", "investigate"])
        self.terminal.assert_awaited_once_with(self.owner, self.issue,
                                              self.owner.running[self.issue.id], self.author, ANY)
        self.lifecycle.assess_only_admission.assert_not_called()
        for hook in self.defaults:
            hook.assert_not_called()

    async def test_normal_author_never_promotes_assessment_or_an_unenrolled_row(self):
        self.lifecycle.managed_codex = None
        self.authorize = self.mount(assess_only=False)
        for state in ("Backlog", "Blocked", "Done"):
            self.issue.state = state
            self.assertFalse(self.owner._is_eligible(self.issue))
            self.assertIsNone(self.owner._dispatch(self.issue))
        self.issue.state = "Todo"
        self.owner._issue_current_state[self.issue.id] = "assess"
        self.assertFalse(self.owner._is_eligible(self.issue))
        self.assertIsNone(self.owner._dispatch(self.issue))
        self.owner._issue_current_state.clear()
        self.admit.return_value = {"approved": True}
        self.assertFalse(self.owner._is_eligible(self.issue))
        self.assertIsNone(self.owner._dispatch(self.issue))
        self.bind.assert_not_called()
        self.terminal.assert_not_called()
        self.assertEqual(self.events, [])

    async def test_exact_scoped_release_wakes_existing_refill_but_ack_alone_does_not(self):
        self.authorize = self.mount(assess_only=False)
        self.owner._uif_request_refill = Mock()
        self.terminal.return_value = True
        self.owner._dispatch(self.issue)
        await self.owner._tasks[self.issue.id]
        self.owner._uif_request_refill.assert_not_called()
        attempt = self.owner.running[self.issue.id]

        async def complete(owner, issue, retained, admission, resume_native):
            self.assertIs(retained, attempt)
            retained.settlement_record.update(phase="complete", scoped_delivery_release_sha256="a" * 64)
            owner.running.pop(issue.id)
            return True

        self.terminal.side_effect = complete
        self.assertTrue(await self.owner._resume_settlement(self.issue, attempt))
        self.owner._uif_request_refill.assert_called_once_with()

    async def test_normal_issue_holds_without_enrolled_full_delivery_continuation(self):
        self.lifecycle.managed_codex = None
        self.mount(assess_only=False, enable_continuation=False)
        self.assertFalse(self.owner._is_eligible(self.issue))
        self.assertIsNone(self.owner._dispatch(self.issue))
        self.admit.assert_not_called()
        self.bind.assert_not_called()
        self.terminal.assert_not_called()

    async def _failed_worker(self, outcome):
        self.continuation = AsyncMock(return_value=False)
        self.terminal.return_value = False
        self.author = replace(self.author, assignment=replace(self.author.assignment, attempts=("c"*64,)))
        self.admit.return_value = self.author
        self.owner._uif_request_refill = Mock()
        def new_record(issue, attempt):
            attempt.settlement_record = dict(state="investigate", issue_id=issue.id,
                original_status=attempt.status, scope_sha256=self.author.assignment.scope_sha256)
            self.owner._save_settlement(issue, attempt.settlement_record)
            return attempt.settlement_record
        self.owner._new_settlement = new_record
        async def fail(owner, issue, attempt):
            attempt.status = "failed"
            attempt.error = "must not log this prompt"
            attempt.native_author_no_start = outcome
            if outcome != "no-route":
                record = new_record(issue, attempt)
                if outcome == "confirmed-not-invoked":
                    record.update(provider_intent={"role": "author"}, provider_outcome="not-invoked")
            await owner._on_worker_exit(issue, attempt)
        type(self.owner)._run_worker = fail
        self.mount(assess_only=False)
        with self.assertLogs("uif.native.observation", level="INFO") as captured:
            self.assertEqual(self.owner._dispatch(self.issue), "registered")
            await self.owner._tasks[self.issue.id]
        self.assertNotIn("must not log", str(captured.output))
        events = [json.loads(entry.getMessage()) for entry in captured.records]
        return self.owner.running[self.issue.id], events

    async def test_no_route_is_routed_to_exact_terminal_and_not_candidate_even_after_restart(self):
        attempt, events = await self._failed_worker("no-route")
        self.continuation.assert_not_awaited()
        self.assertNotIn("scoped_author_no_start", attempt.settlement_record)
        self.terminal.assert_awaited_once_with(self.owner, self.issue, attempt, self.author)
        reasons = [event["reason"] for event in events if event.get("attempt") == "c"*64]
        self.assertLess(reasons.index("author_exit_no_route"), reasons.index("author_no_start_observation"))
        self.assertIn("author_settlement_pending", reasons)
        self.owner._uif_request_refill.assert_not_called()
        cold = SimpleNamespace(state_name="investigate", status="settling",
                               settlement_record=json.loads(json.dumps(attempt.settlement_record)))
        self.owner.running[self.issue.id] = cold
        with self.assertLogs("uif.native.observation", level="INFO") as logs:
            self.assertFalse(await self.owner._resume_settlement(self.issue, cold))
        self.assertIn("c"*64, str(logs.output))
        self.terminal.assert_awaited_with(self.owner, self.issue, cold, None)
        self.assertFalse(hasattr(cold, "native_author_no_start"))
        self.continuation.assert_not_awaited()

    async def test_confirmed_not_invoked_requires_matching_intent_and_no_receipt(self):
        attempt, events = await self._failed_worker("confirmed-not-invoked")
        self.assertIn("author_exit_not_invoked", [e["reason"] for e in events])
        self.terminal.assert_awaited_once_with(self.owner, self.issue, attempt, self.author)
        for contradiction in ({"provider_receipt": {}}, {"provider_outcome": "unknown"},
                              {"provider_intent": {"role": "review"}}):
            saved = attempt.settlement_record
            attempt.settlement_record = {**saved, **contradiction}
            self.assertFalse(await self.owner._resume_settlement(self.issue, attempt))
            attempt.settlement_record = saved
        self.assertEqual(self.terminal.await_count, 1)
        self.continuation.assert_not_awaited()

    async def test_no_start_is_never_inferred_from_absent_intent(self):
        attempt, events = await self._failed_worker(None)
        self.assertNotIn("scoped_author_no_start", attempt.settlement_record)
        self.assertIn("author_exit_failed", [e["reason"] for e in events])
        self.terminal.assert_not_awaited()
        self.continuation.assert_awaited_once()
        self.owner._uif_request_refill.assert_not_called()

    async def test_normal_author_holds_before_spend_when_downstream_owner_is_absent(self):
        self.lifecycle.managed_codex = None
        self.mount(assess_only=False, owners_ready=False)
        self.assertFalse(self.owner._is_eligible(self.issue))
        self.assertIsNone(self.owner._dispatch(self.issue))
        self.admit.assert_not_called()
        self.bind.assert_not_called()
        self.terminal.assert_not_called()

    async def test_retained_normal_original_cannot_fall_back_to_author_only_retirement(self):
        self.mount(assess_only=True)
        attempt = SimpleNamespace(state_name="investigate", settlement_record={
            "scoped_author_original": {"attempt_id": "full-delivery-original"},
            "scoped_author_delivery": True})
        self.assertFalse(await self.owner._resume_settlement(self.issue, attempt))
        self.terminal.assert_not_called()

    async def test_author_requires_exact_enrolled_binding_and_no_successor(self):
        self.authorize = self.mount()
        self.assertTrue(self.owner._is_eligible(self.issue))
        self.assertEqual(self.owner._dispatch(self.issue), "registered")
        await self.owner._tasks[self.issue.id]
        self.assertEqual(self.events, ["enrolled-binding", "native-dispatch", "investigate"])
        self.terminal.assert_awaited_once_with(self.owner, self.issue,
                                              self.owner.running[self.issue.id], self.author)
        for hook in self.defaults:
            hook.assert_not_called()

    async def test_invalid_mismatched_or_retained_author_never_enters(self):
        self.mount()
        for value in (None, replace(self.author, workspace=Path("/another/path")), {"attempt": "author"}):
            self.admit.return_value = value
            self.assertFalse(self.owner._is_eligible(self.issue))
            self.assertIsNone(self.owner._dispatch(self.issue))
        self.admit.return_value = self.author
        self.owner.retry_attempts[self.issue.id] = object()
        self.assertFalse(self.owner._is_eligible(self.issue))
        self.bind.assert_not_called()
        self.assertEqual(self.events, [])
        self.terminal.assert_not_called()

    async def test_paused_pool_and_stale_claim_do_not_dispatch(self):
        self.mount()
        self.owner.pool = SimpleNamespace(is_paused=lambda _: True)
        self.assertIsNone(self.owner._dispatch(self.issue))
        self.bind.assert_not_called()
        self.owner.pool = SimpleNamespace(is_paused=lambda _: False)
        self.bind.side_effect = ValueError("stale authority")
        self.assertIsNone(self.owner._dispatch(self.issue))
        self.assertEqual(self.owner._issue_current_state, {})
        self.assertEqual(self.events, [])

    async def test_assess_stays_on_existing_native_admission_and_exit(self):
        await self._exercise_existing_assess_admission()

    async def test_source_selected_normal_mode_preserves_genuine_assess_without_codex(self):
        self.lifecycle.managed_codex = None
        await self._exercise_existing_assess_admission(normal=True)

    async def _exercise_existing_assess_admission(self, *, normal=False):
        self.mount(assess_only=not normal, allow_assess_admission=normal, enable_author=not normal)
        self.issue.state = "Todo"
        record = {"project": "UIF", "scope_sha256": self.author.assignment.scope_sha256,
                  "attempt": "approved-assess", "read_paths": [], "write_roots": []}
        self.lifecycle.assess_only_admission.return_value = record

        @contextmanager
        def assess_binding(owner, issue, scope, approved, **kwargs):
            self.assertEqual(approved, record)
            self.assertEqual(kwargs["stage"], "assess")
            self.lifecycle.current.return_value = object()
            yield

        self.lifecycle.bind_dispatch = assess_binding
        self.assertTrue(self.owner._is_eligible(self.issue))
        self.assertEqual(self.owner._dispatch(self.issue), "registered")
        await self.owner._tasks[self.issue.id]
        self.admit.assert_not_called()
        self.bind.assert_not_called()
        self.terminal.assert_not_called()
        self.assertEqual(self.events, ["native-dispatch", "assess"])
        self.defaults[2].assert_awaited_once()

    async def test_cold_result_does_not_replay_or_advance(self):
        self.terminal.return_value = False
        self.authorize = self.mount()
        self.owner._dispatch(self.issue)
        await self.owner._tasks[self.issue.id]
        attempt = self.owner.running[self.issue.id]
        self.assertEqual(attempt.settlement_record["scoped_author_original"],
            {"attempt_id": "author-attempt", "scope_sha256": self.author.assignment.scope_sha256,
             "workspace_sha256": self.author.placement_sha256})
        self.assertIsNone(await self.owner._publish_run_report(
            self.issue, attempt, self.author.workspace, "investigate"))
        self.assertFalse(await self.owner._resume_settlement(self.issue, attempt))
        self.assertFalse(await self.owner._on_worker_exit(self.issue, attempt))
        for hook in self.defaults:
            hook.assert_not_called()
        self.assertEqual(self.terminal.await_args_list[-1].args, (self.owner, self.issue, attempt, None))
        self.assertEqual(self.terminal.await_count, 2)

    async def test_cold_result_stays_held_when_current_boot_has_no_author_ports(self):
        self.mount(enable_author=False)
        attempt = SimpleNamespace(state_name="investigate", settlement_record={
            "scoped_author_original": {"attempt_id": "retained-author"}})
        self.assertFalse(await self.owner._resume_settlement(self.issue, attempt))
        self.assertFalse(await self.owner._on_worker_exit(self.issue, attempt))
        for hook in self.defaults:
            hook.assert_not_called()
