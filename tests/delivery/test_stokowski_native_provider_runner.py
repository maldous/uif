import asyncio
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import sys
from types import ModuleType
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, Mock, patch

from uif.native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn
from uif.openrouter_catalogue import OpenRouterCatalogueReader
from uif.provider_catalogue_refresh import ProviderCatalogueRefresh
from uif.provider_discovery import Adapter, NormalProviderDiscovery, ProviderReadCooldown
from uif.provider_pool import PoolRequest, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_provider_observer import OwnerProviderRequest, bind_provider_observer
from uif.stokowski_native_author_receipt import (
    AuthorFileState, NativeAuthorReceipt, restore_native_author_receipt,
)
from uif.stokowski_native_git_publisher import ProtectedGitPublicationReceipt
from uif.stokowski_native_provider_runner import (
    NativeIssueObservation, NativeReviewReservation, NativeRunner, NativeStage, NativeStagePolicy,
    NATIVE_STAGE_POLICIES,
    validate_native_stage_policies,
    PreparedAuthorNoStart, ProviderSnapshot, ReservedSender, install_provider_roster, install_provider_runner,
    provider_pool_reserver,
)


try:
    from stokowski import publication as core_publication
except ModuleNotFoundError as error:
    if error.name != "stokowski":
        raise
    core_publication = None


@dataclass
class Config:
    model: str = "configured"
    fallback_model: str | None = "old-fallback"
    permission_mode: str = "plan"


class ProviderRunnerTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.path = Path("/tmp/provider-fixture")
        self.hooks = SimpleNamespace(before_run=None, after_run=None)
        self.scope = "a" * 64
        self.reserve = AsyncMock()
        self.stock = AsyncMock(side_effect=self.stock_result)
        self.module = self.make_core()
        install_provider_runner(self.module, SimpleNamespace(scope=lambda issue: issue.scope),
                                self.reserve)

    async def stock_result(self, engine, cfg, hooks, prompt, workspace, issue, attempt,
                           on_event, on_pid, env):
        attempt.status = "succeeded"
        attempt.session_id = "stock-session"
        attempt.result_text = "stock result"
        return attempt

    def make_core(self):
        fixture = self

        class Core:
            def __init__(self, issue, attempt):
                self.running = {issue.id: attempt}
                self._tasks = {issue.id: asyncio.current_task()}
                self.claimed = {issue.id}
                self._slot_held = {issue.id}
                self._pending_gates = {}
                self._issue_state_runs = {issue.id: 3}
                self.pool = None
                self.records = []
                self.current = issue
                self.comments = []
                self.authority = {"role": "review", "repo": "owner/repo", "base": "develop"}

            async def _publication_current_issue(self, _issue):
                return self.current

            async def _publication_comments(self, _issue_id):
                return deepcopy(self.comments)

            def _states_for(self, _issue):
                return {
                    "independent-review": SimpleNamespace(publication={"role": "review"}),
                }

            def _delivery_authority(self, _publication):
                return deepcopy(self.authority)

            def _save_settlement(self, _issue, record):
                self.records.append(deepcopy(record))

            def _new_settlement(self, issue, attempt, event=None):
                record = {"phase": "transition", "event": event}
                attempt.settlement_record = record
                self._save_settlement(issue, record)
                return record

            async def _run_worker(self, issue, attempt):
                result = await fixture.module.run_turn(
                    "codex", Config(), fixture.hooks, "native prompt", fixture.path, issue, attempt,
                )
                if result.status == "succeeded":
                    self._new_settlement(issue, attempt)
                return result

        return SimpleNamespace(Orchestrator=Core, run_turn=self.stock)

    def case(self, issue_id="issue", state="investigate"):
        issue = SimpleNamespace(id=issue_id, identifier="FIX-1", state="In Progress",
                                scope=self.scope)
        attempt = SimpleNamespace(
            state_name=state, attempt=0, workspace_path=str(self.path), model=None,
            started_at=None, last_event_at=None, turn_count=0, status="pending",
            session_id=None, result_text="",
        )
        return issue, attempt, self.module.Orchestrator(issue, attempt)

    def sender(self, stage, invoke, *, client="opencode", model="backend/model"):
        return ReservedSender(stage, f"{client}-route", client, model,
                              f"{stage.issue_id}-{stage.stage}-operation", invoke)

    def review_capture_case(self, root: Path):
        self.path = root
        issue = SimpleNamespace(
            id="00000000-0000-0000-0000-000000000003", identifier="UIF-1",
            state="In Progress", title="Use the selected provider", description="Exact scope",
        )
        self.scope = core_publication.scope(issue)
        attempt = SimpleNamespace(
            state_name="independent-review", attempt=0, workspace_path=str(root), model=None,
            started_at=None, last_event_at=None, turn_count=0, status="pending",
            session_id=None, result_text="",
        )
        self.module = self.make_core()
        install_provider_runner(
            self.module, core_publication, self.reserve, capture_review_reservation=True,
        )
        runner = self.module.Orchestrator(issue, attempt)
        runner.comments = [{"body": "Current human context", "id": "comment-1"}]
        metadata = root / ".stokowski"
        metadata.mkdir()
        checkpoint = {
            "issue": issue.identifier, "issue_id": issue.id, "state": "independent-review",
            "run": 3, "scope_sha256": self.scope, "candidate": "c" * 40,
            "branch": "stokowski/uif-1/candidate", "repo": "owner/repo", "base": "develop",
            "kind": "git", "invocation": "1" * 32, "integration_baseline": "b" * 40,
            "human_context_sha256": core_publication.human_context(runner.comments),
        }
        author_invocation = "author-operation"
        artifact_path = "candidate.md"
        artifact_sha256 = "a" * 64
        author_result = {
            "schema": "uif.local-llama-author-artifact/1", "scope_sha256": self.scope,
            "turn": {
                "issue_id": issue.id, "stage": "investigate", "run": 3, "attempt": 0,
                "invocation": author_invocation, "runner": "llama.cpp", "model": "qwen-local",
            },
            "artifact": {"path": artifact_path, "sha256": artifact_sha256, "size_bytes": 12},
            "model_response": {"id": "response-1", "tool_call_id": "tool-1"},
        }
        result_text = json.dumps(author_result, sort_keys=True, separators=(",", ":"))
        receipt_name = sha256((author_invocation + artifact_path).encode()).hexdigest()[:24]
        settlement = {
            "issue_id": issue.id, "identifier": issue.identifier, "state": "investigate",
            "run": 3, "attempt": 0, "scope_sha256": self.scope, "kind": "worker",
            "phase": "complete", "target": "independent-review", "report_posted": True,
            "session_id": "author-session", "result_text": result_text,
            "provider_receipt": {
                "role": "author", "route_id": "local-author", "client": "llama.cpp",
                "model": "qwen-local", "invocation": author_invocation,
                "session_id": "author-session",
                "selected_route": {
                    "route_id": "local-author", "provider": "local-qwen",
                    "client": "llama.cpp", "model": "qwen-local",
                    "client_build_sha256": "2" * 64, "account_sha256": "3" * 64,
                    "credential_epoch_sha256": "4" * 64,
                    "adapter_route_sha256": "5" * 64,
                    "workspace_id": "00000000-0000-0000-0000-000000000001",
                    "project_id": "00000000-0000-0000-0000-000000000002",
                    "repository": "owner/repo", "roles": ["author"],
                },
            },
            "report": {
                "summary": "Bounded local author saved the configured candidate artifact.",
                "claims": [{
                    "claim": "Configured author artifact persisted", "evidence": artifact_sha256,
                    "source": f".stokowski/{receipt_name}.author-receipt.json",
                }],
                "routing": {"issue": issue.identifier, "state": "investigate", "run": 3},
            },
        }
        checkpoint_raw = (json.dumps(checkpoint, sort_keys=True, indent=2) + "\n").encode()
        settlement_raw = (json.dumps(settlement, sort_keys=True, indent=2) + "\n").encode()
        (root / core_publication.BINDING).write_bytes(checkpoint_raw)
        (metadata / "settlement.json").write_bytes(settlement_raw)
        return issue, attempt, runner, checkpoint, checkpoint_raw, settlement, settlement_raw

    async def test_no_route_keeps_assignment_identity_without_provider_session(self):
        from uif.stokowski_diagnostics import diagnostic_scope
        self.reserve.return_value = None
        issue, attempt, owner = self.case("00000000-0000-0000-0000-000000000042")
        original = SimpleNamespace(assignment=SimpleNamespace(attempts=("c"*64,)))
        with diagnostic_scope(issue, original, assignment=True), self.assertLogs("uif.native.observation", "INFO") as logs:
            self.assertIs(await owner._run_worker(issue, attempt), attempt)
        self.assertIsNone(attempt.session_id)
        self.assertEqual(attempt.native_author_no_start, "no-route")
        self.stock.assert_not_awaited()
        events = [json.loads(r.getMessage()) for r in logs.records]
        self.assertEqual([e["reason"] for e in events], ["provider_scoped_entry", "provider_no_eligible_route"])
        self.assertEqual({e["attempt"] for e in events}, {"c"*64})
        self.assertEqual(len({e["operation"] for e in events}), 1)
        self.assertNotIn("native prompt", str(events))

    async def test_reservation_error_is_observed_without_text_or_new_send(self):
        self.reserve.side_effect = TimeoutError("secret fixture")
        issue, attempt, owner = self.case()
        with self.assertLogs("uif.native.observation", "INFO") as logs, self.assertRaises(TimeoutError):
            await owner._run_worker(issue, attempt)
        event = json.loads(logs.records[-1].getMessage())
        self.assertEqual(event["exception_class"], "timeout")
        self.assertNotIn("secret fixture", str(logs.output))
        self.assertFalse(hasattr(attempt, "native_author_no_start"))
        self.reserve.assert_awaited_once()
        self.stock.assert_not_awaited()

    async def test_different_healthy_senders_share_the_native_entry(self):
        leases = []

        async def choose(stage):
            leases.append(stage)
            if stage.issue_id == "first":
                return self.sender(stage, None, client="codex", model="included")

            async def external(call):
                self.assertEqual(call.prompt, "native prompt")
                self.assertEqual(call.stage.role, "author")
                self.assertEqual(call.turn.model, "backend/model")
                return ModelResult(call.turn, "external-session", "external result")

            return self.sender(stage, external)

        self.reserve.side_effect = choose

        async def worker(identifier):
            issue, attempt, runner = self.case(identifier)
            self.assertIs(await runner._run_worker(issue, attempt), attempt)
            return runner.records, attempt

        first, second = await asyncio.gather(worker("first"), worker("second"))
        self.assertEqual([leased.role for leased in leases], ["author", "author"])
        self.assertEqual(first[1].session_id, "stock-session")
        self.assertEqual(second[1].session_id, "external-session")
        self.assertEqual(second[0][-1]["provider_receipt"]["model"], "backend/model")
        self.assertEqual(second[0][-1]["provider_receipt"]["session_id"], "external-session")
        self.assertNotIn("selected_route", second[0][-1]["provider_receipt"])
        self.assertNotIn("provider_intent", second[0][-1])
        self.assertEqual(self.stock.await_args.args[1], replace(Config(), model="included",
                                                                fallback_model=None))

    def install_stage_policies(self, policies):
        self.module = self.make_core()
        install_provider_runner(self.module, SimpleNamespace(scope=lambda issue: issue.scope),
                                self.reserve, stage_policies=policies)

    async def test_declared_custom_model_state_uses_native_reservation_and_capabilities(self):
        policies = dict(NATIVE_STAGE_POLICIES)
        policies["document"] = NativeStagePolicy("author", frozenset({"structured-report"}))
        self.install_stage_policies(policies)
        seen = []

        async def reserve(stage):
            seen.append(stage)
            return self.sender(stage, None, client="claude", model="included-claude")

        self.reserve.side_effect = reserve
        issue, attempt, runner = self.case(state="document")
        await runner._run_worker(issue, attempt)
        self.assertEqual(seen[0].role, "author")
        self.assertEqual(seen[0].required_capabilities, frozenset({"structured-report"}))
        self.assertEqual(self.stock.await_args.args[0], "claude")
        self.assertIsNone(self.stock.await_args.args[1].fallback_model)
        self.assertEqual(runner.records[-1]["provider_receipt"]["role"], "author")

    def test_validate_parsed_workflow_covers_every_ai_state_and_preserves_core_actions(self):
        # Same parsed StateConfig contract; native Core remains an external
        # qualification dependency, not a dependency of offline source CI.
        def StateConfig(*, name, type="agent"):
            return SimpleNamespace(name=name, type=type)

        states = {state: StateConfig(name=state) for state in NATIVE_STAGE_POLICIES}
        states.update({
            "delivery-exception": StateConfig(name="delivery-exception", type="gate"),
            "done": StateConfig(name="done", type="terminal"),
            "seal": StateConfig(name="seal", type="action"),
        })
        self.assertEqual(set(validate_native_stage_policies(states)), set(NATIVE_STAGE_POLICIES))
        states["documentation-rework"] = StateConfig(name="documentation-rework")
        with self.assertRaisesRegex(Unavailable, "documentation-rework"):
            validate_native_stage_policies(states)
        policies = {**NATIVE_STAGE_POLICIES,
                    "documentation-rework": NativeStagePolicy("author", frozenset({"tool-calls"}))}
        self.assertEqual(validate_native_stage_policies(states, policies)["documentation-rework"],
                         policies["documentation-rework"])

    async def test_managed_states_reject_undeclared_state_and_configured_delegation(self):
        self.install_stage_policies(NATIVE_STAGE_POLICIES)
        issue, attempt, runner = self.case(state="undocumented-ai-stage")
        with self.assertRaisesRegex(Unavailable, "no declared provider policy"):
            await runner._run_worker(issue, attempt)
        self.reserve.assert_not_awaited()
        self.reserve.return_value = NativeRunner.CONFIGURED
        for state in NATIVE_STAGE_POLICIES:
            issue, attempt, runner = self.case(state=state)
            with self.assertRaisesRegex(Unavailable, "cannot delegate"):
                await runner._run_worker(issue, attempt)
        self.stock.assert_not_awaited()

    async def test_declared_legacy_state_preserves_explicit_native_delegation(self):
        self.install_stage_policies({"investigate": NativeStagePolicy("author", legacy=True)})
        self.reserve.return_value = NativeRunner.CONFIGURED
        issue, attempt, runner = self.case()
        await runner._run_worker(issue, attempt)
        self.stock.assert_awaited_once()

    async def test_managed_state_outside_worker_cannot_use_stock_runner(self):
        self.install_stage_policies(NATIVE_STAGE_POLICIES)
        issue, attempt, _ = self.case()
        with self.assertRaisesRegex(Unavailable, "requires current worker custody"):
            await self.module.run_turn("codex", Config(), self.hooks, "prompt", self.path,
                                       issue, attempt)
        self.stock.assert_not_awaited()

    async def test_managed_project_preserves_unselected_project_native_path(self):
        self.module = self.make_core()
        install_provider_runner(
            self.module, SimpleNamespace(scope=lambda issue: issue.scope), self.reserve,
            stage_policies=NATIVE_STAGE_POLICIES, managed_projects=frozenset({"UIF"}),
        )
        self.reserve.return_value = None
        issue, attempt, managed = self.case()
        managed.project_name = "UIF"
        await managed._run_worker(issue, attempt)
        self.assertEqual(attempt.error, "No current eligible model route")
        self.stock.assert_not_awaited()
        issue, attempt, unselected = self.case(state="existing-product-specific-stage")
        unselected.project_name = "OffMenu"
        await unselected._run_worker(issue, attempt)
        self.assertEqual(attempt.session_id, "stock-session")
        self.stock.assert_awaited_once()
        self.assertEqual(self.reserve.await_count, 1)

    @skipUnless(core_publication is not None, "pinned Foo Core is unavailable")
    async def test_review_reservation_captures_exact_original_before_provider_intent(self):
        with tempfile.TemporaryDirectory() as directory:
            issue, attempt, runner, checkpoint, checkpoint_raw, settlement, settlement_raw = (
                self.review_capture_case(Path(directory))
            )
            captured = []

            async def complete(call):
                return ModelResult(call.turn, "review-session", "review result")

            async def choose(stage, review):
                self.assertEqual(runner.records, [])
                self.assertIs(type(review), NativeReviewReservation)
                self.assertIs(type(review.issue), NativeIssueObservation)
                self.assertEqual(review.stage, stage)
                self.assertEqual(review.checkpoint_json, checkpoint_raw)
                self.assertEqual(review.author_settlement_json, settlement_raw)
                self.assertEqual(json.loads(review.comments_json), runner.comments)
                self.assertEqual(json.loads(review.authority_json), runner.authority)
                self.assertEqual(review.issue.id, issue.id)
                self.assertEqual(review.issue.state, issue.state)
                self.assertEqual(json.loads(review.checkpoint_json)["candidate"],
                                 checkpoint["candidate"])
                self.assertEqual(
                    json.loads(review.author_settlement_json)["provider_receipt"]["invocation"],
                    settlement["provider_receipt"]["invocation"],
                )
                await review.assert_current()
                captured.append(review)
                return self.sender(stage, complete, client="llama.cpp", model="qwen-review")

            self.reserve.side_effect = choose
            self.assertIs(await runner._run_worker(issue, attempt), attempt)

            self.assertEqual(len(captured), 1)
            self.assertEqual(self.reserve.await_args.args, (captured[0].stage, captured[0]))
            intent = next(record for record in runner.records if "provider_intent" in record)
            self.assertEqual(intent["phase"], "report-unknown")
            self.assertEqual(intent["provider_intent"]["role"], "review")
            self.assertEqual(json.loads(captured[0].author_settlement_json), settlement)

    @skipUnless(core_publication is not None, "pinned Foo Core is unavailable")
    async def test_review_capture_is_optional_but_changed_captured_original_is_held(self):
        for case in ("unbound-checkpoint", "changed-settlement"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as directory:
                self.reserve.reset_mock()
                issue, attempt, runner, checkpoint, _, _, _ = self.review_capture_case(Path(directory))

                async def complete(call):
                    return ModelResult(call.turn, "review-session", "review result")

                send = AsyncMock(side_effect=complete)
                if case == "unbound-checkpoint":
                    checkpoint["issue_id"] = "another-current-issue"
                    (Path(directory) / core_publication.BINDING).write_text(
                        json.dumps(checkpoint, sort_keys=True) + "\n"
                    )

                    async def choose(stage, review):
                        self.assertIsNone(review)
                        return self.sender(stage, send, client="established", model="review")
                else:
                    async def choose(stage, review):
                        (Path(directory) / ".stokowski" / "settlement.json").write_text("{}\n")
                        return self.sender(stage, send, client="llama.cpp", model="qwen-review")
                self.reserve.side_effect = choose

                if case == "unbound-checkpoint":
                    self.assertIs(await runner._run_worker(issue, attempt), attempt)
                    self.reserve.assert_awaited_once()
                    self.assertIsNone(self.reserve.await_args.args[1])
                    send.assert_awaited_once()
                else:
                    with self.assertRaises(Unavailable):
                        await runner._run_worker(issue, attempt)
                    self.assertEqual(runner.records, [])
                    self.reserve.assert_awaited_once()
                    send.assert_not_awaited()

    async def test_review_capture_opt_in_leaves_other_roles_on_legacy_reservation(self):
        self.module = self.make_core()
        install_provider_runner(
            self.module, SimpleNamespace(scope=lambda issue: issue.scope), self.reserve,
            capture_review_reservation=True,
        )
        issue, attempt, runner = self.case(state="investigate")

        async def complete(call):
            return ModelResult(call.turn, "author-session", "author result")

        async def choose(stage):
            return self.sender(stage, complete)

        self.reserve.side_effect = choose
        self.assertIs(await runner._run_worker(issue, attempt), attempt)
        self.reserve.assert_awaited_once()
        self.assertEqual(len(self.reserve.await_args.args), 1)

    async def test_prepared_responses_runs_hook_once_before_reserve_and_invoke(self):
        events = []
        self.hooks.before_run = "fixture hook"
        self.hooks.timeout_ms = 42

        async def hook(*_):
            events.append("prepare")
            return True

        async def choose(stage, prompt, current, prepare):
            self.assertEqual(prompt, "native prompt")
            await prepare()
            with self.assertRaises(Unavailable):
                await prepare()
            events.append("quote")
            route = ProviderRoute(
                "openai-route", "openai-responses", "responses", "one-model",
                "a"*64, "b"*64, "c"*64, "d"*64, "workspace", "project",
                "owner/repo", frozenset({"author"}),
            )

            async def send(call):
                events.append("invoke")
                return ModelResult(call.turn, "session", "confirmed")

            return replace(self.sender(stage, send, client=route.client, model=route.model),
                           route_id=route.route_id, selected_route=route)

        self.module = self.make_core()
        install_provider_runner(
            self.module, SimpleNamespace(scope=lambda issue: issue.scope), self.reserve,
            reserve_prepared_author=choose,
        )
        issue, attempt, runner = self.case()
        with patch.dict("sys.modules", {"stokowski.workspace": SimpleNamespace(run_hook=hook)}):
            await runner._run_worker(issue, attempt)
        self.assertEqual(events, ["prepare", "quote", "invoke"])
        self.reserve.assert_not_awaited()

    async def test_definitive_prepared_decline_falls_through_once_with_same_operation(self):
        events = []
        self.hooks.before_run = "fixture hook"
        self.hooks.timeout_ms = 42
        route = ProviderRoute(
            "fallback-route", "groq", "opencode", "approved-model",
            "a"*64, "b"*64, "c"*64, "d"*64, "workspace", "project",
            "owner/repo", frozenset({"author"}),
        )

        async def hook(*_):
            events.append("prepare")
            return True

        async def choose(stage, prompt, current, prepare):
            await prepare()
            events.append("quote declined")
            request = PoolRequest(
                LinearKey("00000000-0000-0000-0000-000000000001",
                          "00000000-0000-0000-0000-000000000002", stage.issue_id), "owner/repo",
                "a"*64, stage.scope_sha256, "same-operation", "ordinary-software",
                "author", "new", (route.route_id,),
            )
            async def grant():
                events.append("grant")
                await current()
            return PreparedAuthorNoStart(ProviderSnapshot(
                request, (route,), (), {route.provider: route.client}, 2, False, False,
            ), grant)

        async def reserve_fallback(stage, snapshot):
            events.append("fallback")
            async def send(call):
                self.assertEqual(call.turn.invocation, snapshot.request.operation_id)
                await call.assert_current()
                events.append("invoke")
                return ModelResult(call.turn, "session", "confirmed")
            return ReservedSender(stage, route.route_id, route.client, route.model,
                                  snapshot.request.operation_id, send, selected_route=route)

        self.module = self.make_core()
        install_provider_runner(
            self.module, SimpleNamespace(scope=lambda issue: issue.scope), self.reserve,
            reserve_prepared_author=choose, reserve_prepared_fallback=reserve_fallback,
        )
        issue, attempt, runner = self.case("00000000-0000-0000-0000-000000000003")
        with patch.dict("sys.modules", {"stokowski.workspace": SimpleNamespace(run_hook=hook)}):
            await runner._run_worker(issue, attempt)
        self.assertEqual(events, ["prepare", "quote declined", "grant", "fallback",
                                  "grant", "grant", "invoke"])
        self.reserve.assert_not_awaited()

    async def test_prepared_author_cannot_reach_legacy_fallback_after_preparation(self):
        async def choose(stage, prompt, current, prepare):
            await prepare()
            return NotImplemented

        self.module = self.make_core()
        install_provider_runner(
            self.module, SimpleNamespace(scope=lambda issue: issue.scope), self.reserve,
            reserve_prepared_author=choose,
        )
        issue, attempt, runner = self.case()
        with self.assertRaises(Unavailable):
            await runner._run_worker(issue, attempt)
        self.reserve.assert_not_awaited()
        self.assertFalse(runner.records)

    @skipUnless(core_publication is not None, "pinned Foo Core is unavailable")
    async def test_ordinary_owner_uses_current_stage_evidence_without_future_prerequisites(self):
        from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner

        workspace_id = "00000000-0000-0000-0000-000000000001"
        project_id = "00000000-0000-0000-0000-000000000002"
        issue_id = "00000000-0000-0000-0000-000000000003"
        route = ProviderRoute("stock", "codex", "codex", "included", *("a" * 64,) * 4,
                              workspace_id, project_id, "owner/repo", frozenset({"assess", "author"}))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / "FIX-1"
            workspace.mkdir()
            stage = NativeStage(issue_id, workspace.name, "assess", "assess", 1, 0,
                                self.scope, "plan", workspace)
            owner = OrdinaryRouteOwner(root, workspace_id, project_id, "owner/repo",
                                       "b" * 40, (route,)).bind(core_publication)
            self.assertEqual((await owner(stage)).request.role, "assess")
            scoped_owner = OrdinaryRouteOwner(
                root, workspace_id, project_id, "owner/repo", "b" * 40, (route,),
            ).bind(core_publication, scoped_routes=(route,), issue_scope=(issue_id, self.scope, workspace))
            self.assertEqual((await scoped_owner(stage)).request.role, "assess")
            self.assertIs(await scoped_owner(replace(stage, issue_id="other")), NativeRunner.CONFIGURED)
            self.assertIsNone(await scoped_owner(replace(stage, scope_sha256="d" * 64)))
            self.assertIsNone(await scoped_owner(replace(stage, workspace=root.parent / "FIX-1")))
            author = replace(stage, stage="investigate", role="author", permission_mode="workspace-write")
            self.assertIsNone(await owner(author))
            self.assertIs(await owner(replace(stage, workspace=root.parent / "OFF-1")), NativeRunner.CONFIGURED)
            metadata = workspace / ".stokowski"
            metadata.mkdir(mode=0o700)
            record = metadata / "settlement.json"
            record.write_text(json.dumps({"phase": "report-unknown", "issue_id": issue_id}))
            self.assertIsNone(await owner(stage))
            record.write_text(json.dumps({"phase": "complete", "issue_id": "another"}))
            self.assertIsNone(await owner(stage))
            record.write_text(json.dumps({"phase": "complete", "issue_id": issue_id}))
            core_publication._save_working_source(workspace, {
                "phase": "prepared", "issue_id": issue_id, "scope_sha256": self.scope, "run": 1,
                "selection": {"repo": "owner/repo", "ref": "refs/heads/develop", "commit": "b" * 40},
            })
            self.assertEqual((await owner(author)).request.role, "author")
            self.assertIsNone(await owner(replace(author, run=2)))

    async def test_mixed_launcher_reserves_stock_or_hosted_using_current_evidence(self):
        from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing

        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        issue_id = "00000000-0000-0000-0000-000000000003"
        stock = ProviderRoute("stock", "codex", "codex", "included", *("a" * 64,) * 4,
                              workspace, project, "owner/repo", frozenset({"assess"}))
        hosted = replace(stock, route_id="hosted", provider="openrouter",
                         client="opencode", model="test/model:free")
        classifications = {"stock": "available", "hosted": "throttled"}

        def adapter(route):
            async def read():
                return classifications[route.route_id]

            def project(evidence, request):
                return RouteAvailability(route, request, evidence, 1, 5, "a" * 64, True, True, True)

            return Adapter(route, read, project)

        discovery = NormalProviderDiscovery(tuple(map(adapter, (stock, hosted))), clock=lambda: 2,
                                            interval=10, timeout=5)
        async def observe(stage):
            request = PoolRequest(LinearKey(workspace, project, issue_id), "owner/repo",
                                  self.scope, self.scope, "mixed-assess", "ordinary-software",
                                  "assess", "new", ("stock", "hosted"))
            return OwnerProviderRequest(stage, request, (stock, hosted), False, False)

        async def invoke(call):
            return ModelResult(call.turn, "hosted-session", "qualified hosted result")

        async def reserve(stage, choice, review):
            self.assertIsNone(review)
            return ReservedSender(stage, hosted.route_id, hosted.client, hosted.model,
                                  choice.observation.request.operation_id, invoke)

        self.module = self.make_core()
        self.module.MultiOrchestrator = SimpleNamespace(start=AsyncMock())
        bind_mixed_routing(MixedRoutingRelease(discovery, observe, ((hosted, reserve),)))(
            self.module, SimpleNamespace(scope=lambda issue: issue.scope),
        )
        discovery._running = True
        for classification, expected in (("available", "stock-session"), ("hard-quota", "hosted-session")):
            classifications.update(stock=classification,
                                   hosted="throttled" if classification == "available" else "available")
            for reader in discovery.adapters:
                discovery._evidence[reader.route.route_id] = await reader.read()
            issue, attempt, owner = self.case(issue_id, state="assess")
            await owner._run_worker(issue, attempt)
            self.assertEqual(attempt.session_id, expected)
        discovery._evidence.update(stock="hard-quota", hosted="throttled")
        issue, attempt, owner = self.case(issue_id, state="assess")
        await owner._run_worker(issue, attempt)
        self.assertEqual(attempt.error, "No current eligible model route")
        self.assertFalse(owner.records)
        self.stock.assert_awaited_once()
        self.assertIsNone(self.stock.await_args.args[1].fallback_model)

    async def test_ordinary_restoration_uses_only_explicit_native_roles(self):
        from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
        from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkout = root / "UIF-1"
            stage = NativeStage("issue", checkout.name, "investigate", "author", 1, 0,
                                "b" * 64, "plan", checkout)
            owner = OrdinaryRouteOwner(root, "workspace", "project", "maldous/uif", "a" * 40,
                                       (), frozenset({"author", "publish"}))
            observe = owner.bind(None)
            self.assertIs(await observe(stage), NativeRunner.CONFIGURED)
            self.assertIsNone(await observe(replace(stage, stage="assess", role="assess")))
            self.assertTrue(owner.admits_prepared_source(
                checkout, SimpleNamespace(identifier="UIF-1"),
                {"selection": {"repo": "maldous/uif", "ref": "refs/heads/develop", "commit": "a" * 40}},
            ))
            hosted = ProviderRoute("unbound-writer", "openrouter", "opencode", "fixture/author:free",
                                   *("a" * 64,) * 4, "workspace", "project", "maldous/uif",
                                   frozenset({"author"}))
            with self.assertRaises(ValueError):
                replace(owner, routes=(hosted,)).bind(None)
            discovery = NormalProviderDiscovery((), clock=lambda: 2, interval=10, timeout=5)
            with self.assertRaisesRegex(ValueError, "author transport is not enrolled"):
                bind_mixed_routing(MixedRoutingRelease(
                    discovery, replace(owner, routes=(hosted,), native_roles=frozenset({"publish"})),
                ))

    async def test_ordinary_pooled_stock_assessment_uses_the_enrolled_sender(self):
        from uif import stokowski_mixed_routing as mixed
        from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute
        from uif.stokowski_native_stock_assessment import bind_stock_native_assessment
        from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner

        workspace, project, issue_id = (
            f"00000000-0000-0000-0000-{index:012d}" for index in (1, 2, 3)
        )
        stock_route = ProviderRoute("protected-assess", "codex", "codex", "included",
                                    *("a" * 64,) * 4, workspace, project, "maldous/uif",
                                    frozenset({"assess"}))
        hosted_route = replace(stock_route, route_id="hosted-assess", provider="openrouter",
                               client="opencode", model="fixture/assess:free")
        classifications = {"protected-assess": "available", "hosted-assess": "throttled"}

        async def invoke(call):
            return ModelResult(call.turn, "protected-stock-session", "native assessment")

        async def reserve(stage, choice, port):
            self.assertIs(port, stock_port)
            return ReservedSender(stage, stock_route.route_id, stock_route.client, stock_route.model,
                                  choice.observation.request.operation_id, invoke)

        async def hosted_reserve(stage, choice, review):
            self.assertIsNone(review)

            async def hosted_invoke(call):
                return ModelResult(call.turn, "hosted-assess-session", "hosted assessment")

            return ReservedSender(stage, hosted_route.route_id, hosted_route.client, hosted_route.model,
                                  choice.observation.request.operation_id, hosted_invoke)

        def adapter_for(route):
            def project_row(_, request):
                available = classifications[route.route_id]
                return RouteAvailability(route, request, available, 1, 3, "c" * 64, True, True, True)

            return Adapter(route, AsyncMock(return_value=True), project_row)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.path = root / "FIX-1"
            self.module = self.make_core()
            self.module.MultiOrchestrator = SimpleNamespace(start=AsyncMock())
            self.module.Orchestrator._prepare_working_source = AsyncMock()
            owner = OrdinaryRouteOwner(root, workspace, project, "maldous/uif", "b" * 40,
                                       (stock_route, hosted_route), frozenset({"author", "publish"}))
            stock = object.__new__(StockCodexBinding)
            stock.route = StockCodexRoute(stock_route.model, "fixture-user", "pro")
            stock_port = bind_stock_native_assessment(
                owner, route=stock_route, stock=stock, owner_pid=lambda: 3,
                credential_epoch=lambda: stock_route.credential_epoch_sha256,
                assert_isolated=AsyncMock(return_value=True), limit_id="fixture-limit",
                max_turn_seconds=30,
            )
            discovery = NormalProviderDiscovery((adapter_for(hosted_route),),
                                                clock=lambda: 2, interval=5, timeout=1)
            publication = SimpleNamespace(
                scope=lambda issue: issue.scope, _open_scoped_directory=Mock(side_effect=FileNotFoundError),
            )
            with (
                patch.object(mixed, "stock_native_assessment_adapter", return_value=adapter_for(stock_route)),
                patch.object(mixed, "reserve_stock_native_assessment", side_effect=reserve) as reservation,
                patch.object(NormalProviderDiscovery, "observed", return_value=True),
            ):
                release = mixed.MixedRoutingRelease(discovery, owner, ((hosted_route, hosted_reserve),),
                                                   stock_assessment=stock_port)
                with self.assertRaisesRegex(ValueError, "enrolled native owner"):
                    mixed.bind_mixed_routing(replace(
                        release, observe_owner=replace(owner, assessment_source="d" * 40),
                    ))
                mixed.bind_mixed_routing(release)(self.module, publication)
                issue, attempt, core = self.case(issue_id, state="assess")
                await core._run_worker(issue, attempt)
                self.assertEqual(attempt.session_id, "protected-stock-session")
                early = [row for row in core.records
                         if row.get("phase") == "report-unknown" and row.get("result_text")]
                self.assertEqual(len(early), 1)
                self.assertEqual(early[0]["result_text"], "native assessment")
                self.assertIs(early[0]["report_posted"], False)
                self.assertEqual(attempt.settlement_record["result_text"], "native assessment")
                self.assertEqual(attempt.settlement_record["assessment_result_sha256"],
                                 sha256(b"native assessment").hexdigest())
                self.stock.assert_not_called()
                reservation.assert_awaited_once()
                self.assertEqual(attempt.native_provider_receipt["selected_route"]["route_id"],
                                 stock_route.route_id)
                classifications.update({"protected-assess": "hard-quota", "hosted-assess": "available"})
                issue, attempt, core = self.case(issue_id, state="assess")
                await core._run_worker(issue, attempt)
                self.assertEqual(attempt.session_id, "hosted-assess-session")
                self.stock.assert_not_called()
                reservation.assert_awaited_once()
                self.path = root.parent / "FIX-1"
                issue, attempt, core = self.case(issue_id, state="assess")
                await core._run_worker(issue, attempt)
                self.assertEqual(attempt.session_id, "stock-session")
                reservation.assert_awaited_once()

    async def test_mixed_catalogue_preserves_separately_enrolled_assessment(self):
        from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
        from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner

        workspace, project, issue_id = (
            f"00000000-0000-0000-0000-{index:012d}" for index in (1, 2, 3)
        )
        route = ProviderRoute("existing-assess", "openrouter", "opencode", "fixture/assess:free",
                              *("a" * 64,) * 4, workspace, project, "owner/repo", frozenset({"assess"}))

        async def read():
            return True

        def project_row(_, request):
            return RouteAvailability(route, request, "available", 1, 3, "b" * 64, True, True, True)

        async def hosted(call):
            return ModelResult(call.turn, "existing-session", "unchanged hosted result")

        async def reserve(stage, choice, review):
            return ReservedSender(stage, route.route_id, route.client, route.model,
                                  choice.observation.request.operation_id, hosted)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.path = root / "FIX-1"
            self.module = self.make_core()
            self.module.MultiOrchestrator = SimpleNamespace(start=AsyncMock())
            discovery = NormalProviderDiscovery((Adapter(route, read, project_row),),
                                                clock=lambda: 2, interval=5, timeout=1)
            catalogue = OpenRouterCatalogueReader(AsyncMock(), clock=lambda: 2,
                                                 planner=ProviderCatalogueRefresh("openrouter", 1800))
            owner = OrdinaryRouteOwner(root, workspace, project, "owner/repo", "a" * 40, (route,))
            publication = SimpleNamespace(
                scope=lambda issue: issue.scope, _open_scoped_directory=Mock(side_effect=FileNotFoundError),
            )
            with patch.object(NormalProviderDiscovery, "observed", return_value=True):
                bind_mixed_routing(MixedRoutingRelease(
                    discovery, owner, ((route, reserve),), openrouter_catalogue=catalogue,
                ))(self.module, publication)
                issue, attempt, core = self.case(issue_id, state="assess")
                await core._run_worker(issue, attempt)
            self.assertEqual(attempt.session_id, "existing-session")

    async def test_roster_install_keeps_stock_stage_live_during_openrouter_cooldown(self):
        read_started = asyncio.Event()

        async def get_catalogue(url, *, max_bytes):
            self.assertEqual(url, "https://openrouter.ai/api/v1/models?output_modalities=all")
            self.assertGreater(max_bytes, 0)
            read_started.set()
            raise ProviderReadCooldown(300)

        clock = lambda: 10_000
        reader = OpenRouterCatalogueReader(
            get_catalogue, clock=clock, planner=ProviderCatalogueRefresh("openrouter", 900),
        )
        discovery = NormalProviderDiscovery(
            (), clock=clock, interval=10, timeout=5,
            diagnostics=(reader.metadata_adapter("candidate-openrouter"),),
        )
        self.module = self.make_core()

        class NativeService:
            async def start(service):
                async with asyncio.timeout(3):
                    await read_started.wait()
                issue, attempt, owner = self.case(state="assess")
                return await owner._run_worker(issue, attempt)

        self.module.MultiOrchestrator = NativeService

        async def reserve_stock(stage):
            return self.sender(stage, None, client="codex", model="included")

        observe = AsyncMock()
        install_provider_roster(self.module, SimpleNamespace(scope=lambda issue: issue.scope),
                                discovery, observe, AsyncMock(), reserve_stock)
        result = await self.module.MultiOrchestrator().start()
        self.assertEqual(result.session_id, "stock-session")
        self.assertFalse(discovery.active)
        observe.assert_not_awaited()

    async def test_managed_roster_pools_every_ai_role_without_legacy_reservation(self):
        self.module = self.make_core()
        self.module.MultiOrchestrator = SimpleNamespace(start=AsyncMock())
        discovery = NormalProviderDiscovery((), clock=lambda: 2, interval=2, timeout=1)
        observe = AsyncMock(return_value=None)
        legacy = AsyncMock()
        install_provider_roster(
            self.module, SimpleNamespace(scope=lambda issue: issue.scope), discovery,
            observe, AsyncMock(), legacy, stage_policies=NATIVE_STAGE_POLICIES,
        )
        for state, policy in NATIVE_STAGE_POLICIES.items():
            issue, attempt, owner = self.case(state=state)
            await owner._run_worker(issue, attempt)
            self.assertEqual(attempt.status, "failed")
            self.assertEqual(observe.await_args.args[0].required_capabilities,
                             policy.required_capabilities)
        self.assertEqual(observe.await_count, 4)
        legacy.assert_not_awaited()
        self.stock.assert_not_awaited()

    async def test_roster_preserves_unenrolled_native_review_and_holds_enrolled_review(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        issue_id = "00000000-0000-0000-0000-000000000003"
        request = PoolRequest(LinearKey(workspace, project, issue_id), "owner/repo",
                              self.scope, self.scope, "review-operation", "ordinary-software",
                              "review", "new", ("unavailable-reviewer",))

        approved_unenrolled = True

        async def current_owner(stage):
            if stage.issue_id != issue_id:
                return NativeRunner.CONFIGURED if approved_unenrolled else None
            return OwnerProviderRequest(stage, request, (), False, pending_original)

        self.module = self.make_core()
        self.module.MultiOrchestrator = SimpleNamespace(start=AsyncMock())
        discovery = NormalProviderDiscovery((), clock=lambda: 2, interval=2, timeout=1)
        observe = bind_provider_observer(discovery, current_owner)
        alternative = AsyncMock()
        scope = SimpleNamespace(scope=lambda issue: issue.scope)
        install_provider_roster(self.module, scope, discovery, observe, alternative, AsyncMock())

        issue, attempt, owner = self.case(state="independent-review")
        owner._publication_comments = AsyncMock(side_effect=AssertionError("unexpected review capture"))
        self.assertIs(await owner._run_worker(issue, attempt), attempt)
        self.assertEqual(attempt.session_id, "stock-session")
        self.assertNotIn("provider_intent", owner.records[-1])
        owner._publication_comments.assert_not_awaited()
        self.stock.assert_awaited_once()
        self.stock.reset_mock()

        issue, attempt, owner = self.case(state="independent-review")
        owner.current = SimpleNamespace(**{**vars(issue), "scope": "d" * 64})
        with self.assertRaisesRegex(Unavailable, "custody changed before dispatch"):
            await owner._run_worker(issue, attempt)
        self.assertFalse(owner.records)

        approved_unenrolled = False
        issue, attempt, owner = self.case(state="independent-review")
        self.assertIs(await owner._run_worker(issue, attempt), attempt)
        self.assertEqual(attempt.error, "No current eligible model route")
        self.assertFalse(owner.records)

        pending_original = False
        issue, attempt, owner = self.case(issue_id, state="independent-review")
        self.assertIs(await owner._run_worker(issue, attempt), attempt)
        self.assertEqual(attempt.error, "No current eligible model route")
        self.assertFalse(owner.records)

        pending_original = True
        issue, attempt, owner = self.case(issue_id, state="independent-review")
        with self.assertRaisesRegex(UnconfirmedTurn, "requires reconciliation"):
            await owner._run_worker(issue, attempt)
        self.assertFalse(owner.records)
        self.stock.assert_not_awaited()
        alternative.assert_not_awaited()

    @skipUnless(core_publication is not None, "pinned Foo Core is unavailable")
    async def test_hosted_author_distinct_review_and_publish_compose_at_native_seam(self):
        for result in (
            "independent-hosted", "stock", "held", "mismatched-lineage",
            "shared-free", "shared-quota-exhausted", "shared-epoch-drift",
        ):
            with self.subTest(result=result):
                self.stock.reset_mock(side_effect=True)
                await self._mixed_hosted_author_to_publish(result)

    async def _mixed_hosted_author_to_publish(self, mode):
        """Offline composition evidence; external provider and publisher effects are injected."""
        from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
        from uif.stokowski_uif1359_composition import ProtectedPublisherPort, UIF1359CompositionPorts
        from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
        exact_author = "fixture/author-20261205:free"
        exact_review = "fixture/review-20261205:free"

        shared = mode.startswith("shared-")
        workspace_id = ("af4f493a-b39f-4eaf-a9b4-ed11debdf98c" if shared
                        else "00000000-0000-0000-0000-000000000001")
        project_id = ("ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0" if shared
                      else "00000000-0000-0000-0000-000000000002")
        repo = "maldous/uif" if shared else "owner/repo"
        issue_id = "00000000-0000-0000-0000-000000000003"
        pin = "8" * 64
        candidate = "c" * 40
        baseline = "b" * 40
        author = ProviderRoute(
            "hosted-author", "openrouter", "opencode", exact_author if shared else "fixture/author:free",
            "1" * 64, "2" * 64, "3" * 64, "4" * 64,
            workspace_id, project_id, repo, frozenset({"author"}),
        )
        stock = replace(
            author, route_id="stock-held", provider="codex", client="codex",
            model="included", account_sha256="5" * 64,
        )
        reviewer = replace(
            author, route_id="independent-reviewer", provider="openrouter",
            client="opencode", model=exact_review if shared else "fixture/reviewer:free",
            account_sha256=author.account_sha256 if shared else "6" * 64,
            roles=frozenset({"review"}),
        )
        stock_review = replace(stock, route_id="stock-review", roles=frozenset({"review"}))
        publisher_route = replace(
            author, route_id="protected-publisher", provider="github", client="github",
            model="protected-native-git", account_sha256="7" * 64,
            roles=frozenset({"publish"}),
        )

        class PublicationFixture:
            RECORD = Path(".stokowski/publication.json")

            def __init__(self):
                self.record = None
                self.observations = ["absent", "merged"]
                self.canonical_value = None

            def __getattr__(self, name):
                return getattr(core_publication, name)

            def read(self, _workspace, _relative):
                return deepcopy(self.record)

            def clean_head(self, _workspace, _binding):
                return True

            def observe(self, _workspace, _record):
                return self.observations.pop(0)

            def canonical(self, _workspace, _record):
                return deepcopy(self.canonical_value)

        publication_fixture = PublicationFixture()
        destinations = []
        captured_reviews = []

        async def hosted_author(call):
            result = {
                "schema": "uif.hosted-author-result/1",
                "issue_id": call.stage.issue_id,
                "candidate": candidate,
            }
            return ModelResult(
                call.turn, "hosted-platform-turn",
                json.dumps(result, sort_keys=True, separators=(",", ":")),
            )

        def approval(binding):
            return {"verdict": "approve", "routing": {
                **binding,
                "scope": "full-original-issue",
                "scope_complete": True,
                "unresolved_findings": [],
                "remaining_human_decision": False,
            }}

        async def independent_review(call):
            review = captured_reviews[-1]
            checkpoint = json.loads(review.checkpoint_json)
            settlement = json.loads(review.author_settlement_json)
            selected = settlement["provider_receipt"]["selected_route"]
            self.assertEqual(checkpoint["candidate"], candidate)
            self.assertEqual(selected["route_id"], author.route_id)
            self.assertEqual(selected["account_sha256"], author.account_sha256)
            if shared:
                self.assertEqual(selected["account_sha256"], reviewer.account_sha256)
                self.assertEqual(selected["credential_epoch_sha256"], reviewer.credential_epoch_sha256)
            else:
                self.assertNotEqual(selected["account_sha256"], reviewer.account_sha256)
            return ModelResult(call.turn, "independent-review-turn", json.dumps(approval(checkpoint)))

        async def publish(request):
            await request.assert_current()
            destinations.append(request)
            return ProtectedGitPublicationReceipt(
                request.binding, request.operation, request.binding.candidate,
                f"https://github.com/{repo}/pull/1",
            )

        async def observe(stage):
            if stage.role == "author":
                routes = (stock, author)
                author_account = None
                operation = "author-reservation"
            elif stage.role == "review":
                routes = (reviewer, stock_review)
                author_account = "9" * 64 if mode == "mismatched-lineage" else author.account_sha256
                operation = "review-reservation"
            else:
                routes = (publisher_route,)
                author_account = None
                operation = "f" * 32
            request = PoolRequest(
                LinearKey(workspace_id, project_id, stage.issue_id), repo,
                pin, stage.scope_sha256, operation, "ordinary-software", stage.role,
                "new", tuple(route.route_id for route in routes),
                author_account_sha256=author_account,
                author_model=author.model if stage.role == "review" else None,
                openrouter_author_credential_epoch_sha256=(
                    "e" * 64 if mode == "shared-epoch-drift" else author.credential_epoch_sha256
                ) if shared and stage.role == "review" else None,
            )
            return OwnerProviderRequest(stage, request, routes, False, False)

        async def observe_route(route):
            if route in (stock, stock_review):
                return "available" if route == stock_review and mode == "stock" else "hard-quota"
            if route == reviewer and mode == "shared-quota-exhausted":
                return "hard-quota"
            if route == reviewer and mode in ("stock", "held"):
                return "throttled"
            return "available"

        def adapter(route):
            def project(classification, request):
                return RouteAvailability(
                    route, request, classification, 1, 3, pin, True, True, route != stock,
                    openrouter_offer=ExactOpenRouterOffer(
                        route.model, route.model.removesuffix(":free"), "Fixture", "fixture", route.route_id,
                        request.role, pin, 1, 3,
                    ) if shared and route in (author, reviewer) else None,
                )
            return Adapter(route, lambda: observe_route(route), project)

        async def reserve_route(stage, choice, review=None):
            route = choice.route
            if stage.role == "author":
                invoke, operation = hosted_author, "a" * 32
            elif stage.role == "review":
                if type(review) is not NativeReviewReservation:
                    return None
                captured_reviews.append(review)
                invoke, operation = independent_review, "d" * 32
            else:
                self.fail("External reservation cannot publish")
            return ReservedSender(
                stage, route.route_id, route.client, route.model, operation, invoke,
            )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.path = root
            issue = SimpleNamespace(
                id=issue_id, identifier="UIF-1", state="In Progress",
                title="Compose the native runner", description="Exact fixture scope",
            )
            self.scope = core_publication.scope(issue)
            self.module = self.make_core()
            self.module.MultiOrchestrator = SimpleNamespace(start=AsyncMock())
            discovery = NormalProviderDiscovery(
                tuple(map(adapter, (stock, author, reviewer, stock_review, publisher_route))),
                clock=lambda: 2, interval=10, timeout=5,
            )
            discovery._running = True
            for reader in discovery.adapters:
                discovery._evidence[reader.route.route_id] = await reader.read()
            ports = UIF1359CompositionPorts(
                None, SimpleNamespace(route=reviewer), ProtectedPublisherPort(publisher_route, publish),
            )
            bind_mixed_routing(MixedRoutingRelease(
                discovery, observe, ((author, reserve_route), (reviewer, reserve_route)), ports,
            ))(self.module, publication_fixture)

            def attempt(state):
                return SimpleNamespace(
                    state_name=state, attempt=0, workspace_path=str(root), model=None,
                    started_at=None, last_event_at=None, turn_count=0, status="pending",
                    session_id=None, result_text="",
                )

            author_attempt = attempt("investigate")
            author_owner = self.module.Orchestrator(issue, author_attempt)
            await author_owner._run_worker(issue, author_attempt)
            self.assertEqual(author_attempt.session_id, "hosted-platform-turn")
            author_receipt = deepcopy(author_attempt.native_provider_receipt)
            self.assertEqual(author_receipt["selected_route"]["route_id"], author.route_id)

            review_attempt = attempt("independent-review")
            review_owner = self.module.Orchestrator(issue, review_attempt)
            review_owner.comments = [{"id": "comment-1", "body": "Review exact candidate"}]
            checkpoint = {
                "issue": issue.identifier, "issue_id": issue.id,
                "state": "independent-review", "run": 3,
                "scope_sha256": self.scope, "candidate": candidate,
                "branch": "stokowski/uif-1/candidate", "repo": repo,
                "base": "develop", "kind": "git", "invocation": "e" * 32,
                "integration_baseline": baseline,
                "human_context_sha256": core_publication.human_context(review_owner.comments),
            }
            settlement = {
                "issue_id": issue.id, "identifier": issue.identifier,
                "state": "investigate", "run": 3, "attempt": 0,
                "scope_sha256": self.scope, "kind": "worker", "phase": "complete",
                "target": "independent-review", "report_posted": True,
                "session_id": author_attempt.session_id,
                "result_text": author_attempt.result_text,
                "provider_receipt": author_receipt,
                "report": {"routing": {
                    "issue": issue.identifier, "state": "investigate", "run": 3,
                }},
            }
            metadata = root / ".stokowski"
            metadata.mkdir()
            (root / core_publication.BINDING).write_text(json.dumps(checkpoint) + "\n")
            (metadata / "settlement.json").write_text(json.dumps(settlement) + "\n")

            async def stock_verdict(*args, **kwargs):
                self.assertEqual(args[0], "codex")
                self.assertIsNone(args[1].fallback_model)
                attempt = await self.stock_result(*args, **kwargs)
                attempt.result_text = json.dumps(approval(checkpoint))
                return attempt

            self.stock.side_effect = stock_verdict
            await review_owner._run_worker(issue, review_attempt)
            if mode in ("held", "mismatched-lineage", "shared-quota-exhausted", "shared-epoch-drift"):
                self.assertEqual(review_attempt.error, "No current eligible model route")
                self.assertFalse(destinations)
                self.assertFalse(review_owner.records)
                self.stock.assert_not_awaited()
                return
            chosen = stock_review if mode == "stock" else reviewer
            expected_session = "stock-session" if mode == "stock" else "independent-review-turn"
            self.assertEqual(review_attempt.session_id, expected_session)
            self.assertEqual(
                review_attempt.native_provider_receipt["selected_route"]["account_sha256"],
                chosen.account_sha256,
            )

            operation = "f" * 32
            publication_fixture.record = {
                "binding": checkpoint,
                "accepted_review": json.loads(review_attempt.result_text),
                "publication_intent": {"binding": checkpoint, "operation": operation},
            }
            from uif.stokowski_native_git_publisher import register_native_git_publication

            stage = NativeStage(issue_id, issue.identifier, "publish", "publish", 3, 0,
                                self.scope, "workspace-write", root)
            accepted = publication_fixture.record["accepted_review"]
            stale = approval({**checkpoint, "candidate": "4" * 40})
            findings = approval(checkpoint)
            findings["routing"]["unresolved_findings"] = ["unresolved fixture finding"]
            for invalid in ({"accepted": True}, stale, findings):
                publication_fixture.record["accepted_review"] = invalid
                with self.assertRaisesRegex(ValueError, "does not accept this exact full Git candidate"):
                    register_native_git_publication(stage, runner="github", model="protected-native-git",
                                                    publication=publication_fixture)
            publication_fixture.record["accepted_review"] = accepted
            self.assertEqual(destinations, [])
            publication_fixture.canonical_value = {
                "binding": checkpoint,
                "pr": {"url": f"https://github.com/{repo}/pull/1"},
                "integration_status": "ahead",
            }
            publish_attempt = attempt("publish")
            publish_owner = self.module.Orchestrator(issue, publish_attempt)
            await publish_owner._run_worker(issue, publish_attempt)

            self.assertEqual(publish_attempt.session_id, "github-publication:" + operation)
            self.assertEqual(len(destinations), 1)
            self.assertEqual(destinations[0].binding.candidate, candidate)
            self.assertEqual(destinations[0].operation, operation)
            if mode == "stock":
                self.stock.assert_awaited_once()
            else:
                self.stock.assert_not_awaited()

    async def test_pool_passes_capture_only_to_the_selected_review_route(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        issue_id = "00000000-0000-0000-0000-000000000003"
        stage = NativeStage(issue_id, "UIF-1", "independent-review", "review", 3, 0,
                            self.scope, "plan", self.path)
        route = ProviderRoute(
            "review-route", "local-review", "llama.cpp", "qwen-review",
            "1" * 64, "2" * 64, "3" * 64, "4" * 64, workspace, project,
            "owner/repo", frozenset({"review"}),
        )
        request = PoolRequest(
            LinearKey(workspace, project, issue_id), "owner/repo", "5" * 64,
            self.scope, "review-operation", "ordinary-software", "review", "new",
            (route.route_id,), author_account_sha256="6" * 64,
        )
        observation = RouteAvailability(
            route, request, "available", 1, 3, "7" * 64, True, True, True,
        )
        snapshot = ProviderSnapshot(
            request, (route,), (observation,), {route.provider: route.client}, 2, False, False,
        )

        async def current():
            return None

        capture = NativeReviewReservation(
            stage, NativeIssueObservation(issue_id, "UIF-1", "In Progress", "Title", "Scope"),
            b"{}", b"[]", b"{}", b"{}", "8" * 64, current,
        )
        reserved = ReservedSender(
            stage, route.route_id, route.client, route.model, "review-send", AsyncMock(),
        )
        reserve_route = AsyncMock(return_value=reserved)
        reserve = provider_pool_reserver(
            AsyncMock(return_value=snapshot), reserve_route, AsyncMock(),
        )

        self.assertEqual((await reserve(stage, capture)).selected_route, route)
        self.assertIs(reserve_route.await_args.args[2], capture)
        reserve_route.reset_mock(return_value=True)
        reserve_route.return_value = None
        self.assertIsNone(await reserve(stage, None))
        self.assertIsNone(reserve_route.await_args.args[2])
        with self.assertRaisesRegex(Unavailable, "does not match this stage"):
            await reserve(replace(stage, role="author", stage="investigate"), capture)

    async def test_all_native_roles_pass_the_actual_role(self):
        async def complete(call):
            return ModelResult(call.turn, "non-codex", "result")

        async def choose(stage):
            return self.sender(stage, complete)

        self.reserve.side_effect = choose
        for state, role in (("assess", "assess"), ("investigate", "author"),
                            ("independent-review", "review"), ("publish", "publish")):
            issue, attempt, runner = self.case(state=state)
            await runner._run_worker(issue, attempt)
            self.assertEqual(runner.records[-1]["provider_receipt"]["role"], role)
        self.stock.assert_not_awaited()

    async def test_lost_result_preserves_original_without_fallback(self):
        issue, attempt, runner = self.case()
        send = AsyncMock(side_effect=TimeoutError())

        async def choose(stage):
            return self.sender(stage, send)

        self.reserve.side_effect = choose
        with self.assertRaises(UnconfirmedTurn):
            await runner._run_worker(issue, attempt)
        self.assertEqual(runner.records[-1]["phase"], "report-unknown")
        self.assertEqual(runner.records[-1]["provider_intent"]["invocation"],
                         "issue-investigate-operation")
        self.assertNotIn("provider_receipt", runner.records[-1])
        send.assert_awaited_once()
        self.stock.assert_not_awaited()

    async def test_pool_retains_exact_original_route_on_success_and_unknown_result(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        issue_id = "00000000-0000-0000-0000-000000000003"
        pin = self.scope
        route = ProviderRoute("author-route", "opencode-zen", "opencode", "exact-free",
                              "b" * 64, "c" * 64, "d" * 64, "e" * 64,
                              workspace, project, "owner/repo", frozenset({"author", "assess"}))
        request = PoolRequest(LinearKey(workspace, project, issue_id), "owner/repo",
                              pin, pin, "operation", "ordinary-software", "author", "new",
                              (route.route_id,))
        observation = RouteAvailability(route, request, "available", 1, 3, pin, True, True, True)
        snapshot = ProviderSnapshot(request, (route,), (observation,),
                                    {route.provider: route.client}, 2, False, False)
        expected_route = {
            "route_id": "author-route", "provider": "opencode-zen", "client": "opencode",
            "model": "exact-free", "client_build_sha256": "b" * 64, "account_sha256": "c" * 64,
            "credential_epoch_sha256": "d" * 64, "adapter_route_sha256": "e" * 64,
            "workspace_id": workspace, "project_id": project, "repository": "owner/repo",
            "roles": ["assess", "author"],
        }

        for outcome in ("success", "unknown", "mismatched-account"):
            with self.subTest(outcome=outcome):
                issue, attempt, runner = self.case(issue_id)
                send = AsyncMock()

                async def complete(call):
                    self.assertEqual(runner.records[-1]["provider_intent"]["selected_route"],
                                     expected_route)
                    if outcome == "unknown":
                        raise TimeoutError
                    return ModelResult(call.turn, "session", "confirmed")

                async def reserve_route(stage, _choice):
                    supplied = (replace(route, account_sha256="f" * 64)
                                if outcome == "mismatched-account" else None)
                    return ReservedSender(stage, route.route_id, route.client, route.model,
                                          "exact-original", send, supplied)

                send.side_effect = complete
                self.reserve.side_effect = provider_pool_reserver(
                    AsyncMock(return_value=snapshot), reserve_route, AsyncMock(),
                )

                if outcome == "mismatched-account":
                    with self.assertRaisesRegex(Unavailable, "differs from selected exact route"):
                        await runner._run_worker(issue, attempt)
                    send.assert_not_awaited()
                    self.assertEqual(runner.records, [])
                    continue
                if outcome == "unknown":
                    with self.assertRaises(UnconfirmedTurn):
                        await runner._run_worker(issue, attempt)
                else:
                    await runner._run_worker(issue, attempt)

                send.assert_awaited_once()
                record = json.loads(json.dumps(runner.records[-1]))
                intent = record["provider_intent"]
                self.assertEqual(intent["invocation"], "exact-original")
                self.assertEqual(intent["selected_route"], expected_route)
                if outcome == "unknown":
                    self.assertEqual(record["phase"], "report-unknown")
                    self.assertNotIn("provider_receipt", record)
                else:
                    self.assertEqual(record["provider_receipt"], {**intent, "session_id": "session"})
        self.stock.assert_not_awaited()

    async def test_proved_pre_send_unavailability_retires_intent(self):
        issue, attempt, runner = self.case()
        send = AsyncMock(side_effect=Unavailable("transport refused before dispatch"))

        async def choose(stage):
            return self.sender(stage, send)

        self.reserve.side_effect = choose
        self.assertIs(await runner._run_worker(issue, attempt), attempt)
        self.assertEqual(runner.records[-1]["phase"], "complete")
        self.assertEqual(runner.records[-1]["provider_outcome"], "not-invoked")
        self.assertEqual(attempt.status, "failed")
        self.stock.assert_not_awaited()

    async def _assess_fallback_fixture(self, first_outcome):
        first = ProviderRoute("first", "openrouter", "opencode", "exact-free", self.scope, self.scope,
                              self.scope, self.scope, "workspace", "project", "owner/repo",
                              frozenset({"assess"}))
        second = replace(first, route_id="second", model="exact-free-next")
        sent = []
        async def first_send(call):
            sent.append(call.turn)
            raise first_outcome

        async def second_send(call):
            sent.append(call.turn)
            return ModelResult(call.turn, "next-session", "assessment report")

        async def choose(stage):
            return ReservedSender(stage, first.route_id, first.client, first.model, "operation",
                                  first_send, first, assess_roster=frozenset({"first", "second"}))

        async def fallback(stage, excluded, roster):
            self.assertEqual(roster, frozenset({"first", "second"}))
            self.assertEqual(excluded, frozenset({"first"}))
            self.assertEqual(owner.records[-1]["provider_outcome"], "not-invoked")
            return ReservedSender(stage, second.route_id, second.client, second.model, "operation",
                                  second_send, second)

        self.module = self.make_core()
        reserve = AsyncMock(side_effect=fallback)
        install_provider_runner(self.module, SimpleNamespace(scope=lambda issue: issue.scope),
                                choose, reserve_assess_fallback=reserve)
        issue, attempt, owner = self.case(state="assess")
        self.hooks.before_run = "read-only fixture hook"
        self.hooks.timeout_ms = 20
        hook = AsyncMock(return_value=True)
        # This fixture tests hook ordering, not Core's subprocess hook engine.
        # Supply only its import contract in minimal offline CI; when Core is
        # installed, patch the genuine implementation for the same assertions.
        workspace_fixture = ModuleType("stokowski.workspace")
        workspace_fixture.run_hook = hook
        modules = (nullcontext() if core_publication is not None else
                   patch.dict(sys.modules, {"stokowski": ModuleType("stokowski"),
                                            "stokowski.workspace": workspace_fixture}))
        with modules, patch("stokowski.workspace.run_hook", hook):
            if isinstance(first_outcome, Unavailable):
                result = await owner._run_worker(issue, attempt)
                self.assertEqual(result.status, "succeeded")
                self.assertEqual(result.session_id, "next-session")
                self.assertEqual([turn.model for turn in sent], [first.model, second.model])
                self.assertTrue(all(turn.invocation == "operation" for turn in sent))
                self.assertTrue(any(record.get("assess_no_starts", [{}])[0].get("route_id") == "first"
                                    for record in owner.records))
                reserve.assert_awaited_once()
            else:
                with self.assertRaises(UnconfirmedTurn):
                    await owner._run_worker(issue, attempt)
                self.assertEqual([turn.model for turn in sent], [first.model])
                self.assertEqual(owner.records[-1]["phase"], "report-unknown")
                reserve.assert_not_awaited()
            hook.assert_awaited_once()

    async def test_assess_assessed_fallback_only_after_confirmed_no_start(self):
        await self._assess_fallback_fixture(Unavailable("correlated pre-entry refusal"))

    async def test_assess_does_not_substitute_unknown_effect(self):
        await self._assess_fallback_fixture(TimeoutError("transport timed out"))

    async def test_writer_postimages_are_retained_with_the_exact_completed_route(self):
        issue, attempt, runner = self.case()
        route = ProviderRoute(
            "author-route", "openrouter", "opencode", "exact-free", "b" * 64, "c" * 64,
            "d" * 64, "e" * 64, "workspace", "project", "owner/repo", frozenset({"author"}),
        )
        operation = "f" * 32
        session = "exact-writer-session"
        preimage = AuthorFileState("candidate.md", None, None, None)
        postimage = AuthorFileState("candidate.md", "100644", "1" * 64, "2" * 40)
        receipt = NativeAuthorReceipt(
            issue.id, issue.identifier, issue.scope, "investigate", "author", 3, 0, operation,
            route.route_id, route.client, route.model, session, route, operation, "3" * 40,
            (4, 5), (preimage,), (postimage,), 4096, True, True,
        )

        async def choose(stage):
            async def invoke(call):
                return ModelResult(call.turn, session, "completed writer report", receipt)
            return ReservedSender(stage, route.route_id, route.client, route.model, operation, invoke, route)

        self.reserve.side_effect = choose
        await runner._run_worker(issue, attempt)
        original = next(row for row in runner.records if row.get("provider_receipt"))
        self.assertEqual(original["phase"], "report-unknown")
        self.assertEqual(original["session_id"], session)
        self.assertEqual(original["provider_intent"]["invocation"], operation)
        record = runner.records[-1]
        self.assertEqual(record["provider_receipt"], original["provider_receipt"])
        self.assertNotIn("author_workspace_receipt", record["provider_intent"])
        value = record["provider_receipt"]["author_workspace_receipt"].encode("ascii")
        self.assertEqual(restore_native_author_receipt(value, route=route, operation=operation, session_id=session),
                         receipt)
        self.stock.assert_not_awaited()

    async def test_wrong_reservation_and_changed_owner_never_send(self):
        issue, attempt, runner = self.case()
        send = AsyncMock()

        async def wrong(stage):
            return self.sender(replace(stage, issue_id="another"), send)

        self.reserve.side_effect = wrong
        with self.assertRaises(Unavailable):
            await runner._run_worker(issue, attempt)

        async def moved(stage):
            runner.current = SimpleNamespace(**{**vars(issue), "state": "Done"})
            return self.sender(stage, send)

        self.reserve.side_effect = moved
        with self.assertRaises(Unavailable):
            await runner._run_worker(issue, attempt)
        self.assertEqual(runner.records, [])
        send.assert_not_awaited()
        self.stock.assert_not_awaited()

    async def test_shared_reserver_distributes_confirmed_routes_and_requires_reservation(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        pin = self.scope
        routes = (
            ProviderRoute("stock", "codex", "codex", "included", pin, pin, pin, pin,
                          workspace, project, "owner/repo", frozenset({"author"})),
            ProviderRoute("other", "opencode-zen", "opencode", "exact-free", pin,
                          "b" * 64, pin, pin, workspace, project, "owner/repo", frozenset({"author"})),
        )

        async def observe(stage):
            stage_project = (project if stage.issue_identifier == "FIX-1"
                             else "00000000-0000-0000-0000-000000000005")
            stage_routes = tuple(replace(route, project_id=stage_project) for route in routes)
            request = PoolRequest(LinearKey(workspace, stage_project, stage.issue_id), "owner/repo",
                                  pin, stage.scope_sha256, "operation", "ordinary-software",
                                  stage.role, "new", tuple(route.route_id for route in stage_routes))
            observations = tuple(RouteAvailability(route, request, "available", 1, 3, pin,
                                                    True, True, True) for route in stage_routes)
            return ProviderSnapshot(request, stage_routes, observations, {r.provider: r.client for r in routes},
                                    2, False, False)

        async def make_reservation(stage, choice):
            route = choice.route
            return ReservedSender(stage, route.route_id, route.client, route.model,
                                  "reserved-operation", AsyncMock())

        reserve_route = AsyncMock(side_effect=make_reservation)
        reserve_other_role = AsyncMock(return_value=None)
        reserve = provider_pool_reserver(observe, reserve_route, reserve_other_role)
        stage = NativeStage("00000000-0000-0000-0000-000000000003", "FIX-1", "investigate",
                            "author", 1, 0, pin, "plan", self.path)
        second_project = replace(stage, issue_id="00000000-0000-0000-0000-000000000004",
                                 issue_identifier="FIX-2")
        ordered = (stage, second_project) * 4
        self.assertEqual([(await reserve(turn)).route_id for turn in ordered],
                         ["stock", "stock", "other", "other"] * 2)
        reserve_route.side_effect = None
        reserve_route.return_value = None
        self.assertIsNone(await reserve(stage))
        publish = replace(stage, role="publish", stage="publish")
        self.assertIsNone(await reserve(publish))
        reserve_other_role.assert_awaited_once_with(publish)

    async def test_pooled_lifecycle_roles_never_fall_back_to_the_legacy_sender(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        issue = "00000000-0000-0000-0000-000000000003"
        pin = self.scope
        observe = AsyncMock()
        legacy = AsyncMock()

        async def make_reservation(stage, choice):
            return self.sender(stage, AsyncMock(), model=choice.route.model)

        reserve_route = AsyncMock(side_effect=make_reservation)
        reserve = provider_pool_reserver(
            observe, reserve_route, legacy, pooled_lifecycle_roles=("assess", "publish"),
        )
        for role in ("assess", "publish"):
            with self.subTest(role=role):
                stage = NativeStage(issue, "FIX-1", role, role, 2, 0, pin, "plan", self.path)
                route = ProviderRoute("opencode-route", "opencode-zen", "opencode", "exact-free",
                                      pin, pin, pin, pin, workspace, project, "owner/repo",
                                      frozenset({role}))
                stock = replace(route, route_id="stock", provider="codex",
                                client="codex", model="included")
                request = PoolRequest(
                    LinearKey(workspace, project, issue), "owner/repo", pin, pin, "operation",
                    "ordinary-software", role, "new", (stock.route_id, route.route_id),
                )
                denied = RouteAvailability(stock, request, "hard-quota", 1, 3, pin, True, True, False)
                available = RouteAvailability(route, request, "available", 1, 3, pin, True, True, True)
                snapshot = ProviderSnapshot(request, (stock, route), (denied, available),
                                            {"codex": "codex", "opencode-zen": "opencode"},
                                            2, False, False)
                observe.return_value = snapshot
                self.assertEqual((await reserve(stage)).route_id, route.route_id)
                reserve_route.assert_awaited_once()
                reserve_route.reset_mock()

                observe.return_value = replace(snapshot, pending_original=True)
                with self.assertRaisesRegex(UnconfirmedTurn, "requires reconciliation"):
                    await reserve(stage)
                observe.return_value = replace(snapshot, observations=(denied,))
                self.assertIsNone(await reserve(stage))
                observe.return_value = None
                self.assertIsNone(await reserve(stage))
                reserve_route.assert_not_awaited()
                legacy.assert_not_awaited()

    async def test_shared_reserver_uses_next_qualified_route_after_explicit_no_start(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        pin = self.scope
        routes = (
            ProviderRoute("first", "codex", "codex", "included", pin, pin, pin, pin,
                          workspace, project, "owner/repo", frozenset({"author"})),
            ProviderRoute("next", "opencode-zen", "opencode", "exact-free", pin,
                          "b" * 64, pin, pin, workspace, project, "owner/repo",
                          frozenset({"author"})),
        )
        stage = NativeStage("00000000-0000-0000-0000-000000000003", "FIX-1", "investigate",
                            "author", 1, 0, pin, "plan", self.path)
        request = PoolRequest(LinearKey(workspace, project, stage.issue_id), "owner/repo", pin,
                              stage.scope_sha256, "operation", "ordinary-software", "author", "new",
                              tuple(route.route_id for route in routes))
        snapshot = ProviderSnapshot(
            request, routes,
            tuple(RouteAvailability(route, request, "available", 1, 3, pin, True, True, True)
                  for route in routes),
            {route.provider: route.client for route in routes}, 2, False, False,
        )

        reserve_route = AsyncMock(side_effect=(None, ReservedSender(
            stage, "next", "opencode", "exact-free", "next-operation", AsyncMock(),
        )))
        reserve = provider_pool_reserver(AsyncMock(return_value=snapshot), reserve_route, AsyncMock())

        sender = await reserve(stage)

        self.assertEqual(sender.route_id, "next")
        self.assertEqual([call.args[1].route.route_id for call in reserve_route.await_args_list],
                         ["first", "next"])

    async def test_shared_reserver_does_not_fail_over_an_exception_or_cancellation(self):
        workspace = "00000000-0000-0000-0000-000000000001"
        project = "00000000-0000-0000-0000-000000000002"
        pin = self.scope
        routes = (
            ProviderRoute("first", "codex", "codex", "included", pin, pin, pin, pin,
                          workspace, project, "owner/repo", frozenset({"author"})),
            ProviderRoute("next", "opencode-zen", "opencode", "exact-free", pin,
                          "b" * 64, pin, pin, workspace, project, "owner/repo",
                          frozenset({"author"})),
        )
        stage = NativeStage("00000000-0000-0000-0000-000000000003", "FIX-1", "investigate",
                            "author", 1, 0, pin, "plan", self.path)
        request = PoolRequest(LinearKey(workspace, project, stage.issue_id), "owner/repo", pin,
                              stage.scope_sha256, "operation", "ordinary-software", "author", "new",
                              tuple(route.route_id for route in routes))
        snapshot = ProviderSnapshot(
            request, routes,
            tuple(RouteAvailability(route, request, "available", 1, 3, pin, True, True, True)
                  for route in routes),
            {route.provider: route.client for route in routes}, 2, False, False,
        )
        observe = AsyncMock(return_value=snapshot)

        denied = AsyncMock(side_effect=Unavailable("reservation effect unknown"))
        reserve = provider_pool_reserver(observe, denied, AsyncMock())
        with self.assertRaisesRegex(Unavailable, "reservation effect unknown"):
            await reserve(stage)
        self.assertEqual(denied.await_count, 1)

        cancelled = AsyncMock(side_effect=asyncio.CancelledError())
        reserve = provider_pool_reserver(observe, cancelled, AsyncMock())
        with self.assertRaises(asyncio.CancelledError):
            await reserve(stage)
        self.assertEqual(cancelled.await_count, 1)
