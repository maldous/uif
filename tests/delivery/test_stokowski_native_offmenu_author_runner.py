"""Guards for the narrowly scoped prepared OffMenu author runner."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from uif import stokowski_native_offmenu_author_runner as author_runner


try:
    from stokowski import config, models
except ImportError:
    config = models = None


@unittest.skipIf(models is None, "requires the retained native Core fixture")
class PreparedOffMenuAuthorRunnerTests(unittest.IsolatedAsyncioTestCase):
    """Only an unchanged prepared investigate turn may become workspace-write."""

    def setUp(self, project="OffMenu"):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.issue = models.Issue("offmenu-fixture", "UIF-507", "fixture", state="In Progress")
        self.attempt = models.RunAttempt(
            self.issue.id, self.issue.identifier, workspace_path=str(self.workspace),
            state_name="investigate")
        self.record = {
            "phase": "prepared", "issue_id": self.issue.id, "run": 3,
            "scope_sha256": "fixture-scope", "selection": {
                "branch": "fixture-branch", "commit": "0123456789abcdef"},
            "human_context_sha256": "fixture-human-context",
            "source_comment_id": "source-comment",
        }

        class FixtureOrchestrator:
            async def _prepare_working_source(owner, path, issue, comments):
                return owner.prepared_record

        self.owner = FixtureOrchestrator()
        self.owner.project_name = project
        self.owner.prepared_record = self.record
        self.owner.running = {self.issue.id: self.attempt}
        self.owner._tasks = {}
        self.owner._issue_current_state = {self.issue.id: "investigate"}
        self.owner._issue_state_runs = {self.issue.id: 3}
        self.owner.claimed = {self.issue.id}
        self.owner._slot_held = {self.issue.id}
        self.owner._pending_gates = set()
        self.owner.pool = SimpleNamespace(is_paused=Mock(return_value=False))
        self.owner.cfg = SimpleNamespace(
            linear_states=SimpleNamespace(active="In Progress"),
            tracker=SimpleNamespace(project_slug="fixture"),
            terminal_linear_states=Mock(return_value=["Done", "Closed"]))
        self.owner._publication_current_issue = AsyncMock(return_value=self.issue)
        self.owner._publication_comments = AsyncMock(return_value=[{"id": "source-comment"}])

        self.native_run = AsyncMock(side_effect=lambda *args, **kwargs: args[6])
        self.orchestrator = SimpleNamespace(
            Orchestrator=FixtureOrchestrator, run_turn=self.native_run,
            CODEX_MAX_PROMPT_CHARS=1_048_576,
            state_key=lambda state: state.lower().replace(" ", "-"))
        self.publication = SimpleNamespace(
            scope=Mock(return_value="fixture-scope"),
            git=Mock(side_effect=self.git),
            _read_working_source=Mock(return_value=dict(self.record)),
            human_context=Mock(return_value="fixture-human-context"),
            working_source_readback=Mock(return_value="source-comment"),
        )
        if project == "OffMenu":
            author_runner.install_prepared_offmenu_author(self.orchestrator, self.publication)
        else:
            from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
            route = SimpleNamespace(roles=frozenset({"author"}))
            owner = OrdinaryRouteOwner(self.workspace, "workspace", "project",
                                       "maldous/uif", "a" * 40, (route,))
            self.workspace = self.workspace / self.issue.identifier
            self.workspace.mkdir()
            self.attempt.workspace_path = str(self.workspace)
            self.record["selection"].update(repo="maldous/uif", ref="refs/heads/develop", commit="a" * 40)
            author_runner.install_prepared_author(
                self.orchestrator, self.publication, project=project,
                admits_source=owner.admits_prepared_source,
            )
        self.claude = config.ClaudeConfig(permission_mode="plan")
        self.hooks = config.HooksConfig()

    def git(self, path, *args):
        self.assertEqual(path, self.workspace)
        if args == ("branch", "--show-current"):
            return "fixture-branch"
        if args == ("rev-parse", "HEAD^{commit}"):
            return self.record["selection"]["commit"]
        self.fail(f"unexpected git invocation: {args}")

    async def prepare(self):
        self.owner._tasks[self.issue.id] = asyncio.current_task()
        return await self.owner._prepare_working_source(self.workspace, self.issue, [])

    async def invoke_runner(self, *, workspace=None, hooks=None):
        return await self.orchestrator.run_turn(
            "codex", self.claude, hooks or self.hooks, "fixture prompt",
            workspace or self.workspace, self.issue, self.attempt,
            on_event="event", on_pid="pid", env={"FIXTURE": "1"})

    async def test_prepared_turn_is_workspace_write_once_and_delegates_unchanged(self):
        self.assertEqual(await self.prepare(), self.record)

        result = await self.invoke_runner()

        self.assertIs(result, self.attempt)
        call = self.native_run.await_args
        self.assertEqual(call.args[0], "codex")
        self.assertEqual(call.args[1].permission_mode, "auto")
        self.assertIs(call.args[2], self.hooks)
        launch_marker, original_prompt = call.args[3].split("\n\n", 1)
        self.assertEqual(original_prompt, "fixture prompt")
        self.assertTrue(launch_marker.startswith("<!-- stokowski:effective-launch "))
        self.assertTrue(launch_marker.endswith(" -->"))
        declaration = json.loads(launch_marker.removeprefix(
            "<!-- stokowski:effective-launch ").removesuffix(" -->"))
        self.assertEqual(declaration, {
            "configured_permission_mode": "plan",
            "configured_permission_mode_note": "workflow default below; verified prepared author launch is writable",
            "effective_permission_mode": "workspace-write",
            "issue_id": self.issue.id,
            "issue_identifier": self.issue.identifier,
            "isolated_workspace": {"check_authority": True, "write_authority": True},
            "owning_source_receipt": "source-comment",
            "run": 3,
            "scope_sha256": "fixture-scope",
            "source_commit": "0123456789abcdef",
            "source_ref": None,
            "source_repository": None,
            "attempt": self.attempt.attempt,
        })
        self.assertEqual(call.args[4:7], (self.workspace, self.issue, self.attempt))
        self.assertEqual(call.kwargs, {"on_event": "event", "on_pid": "pid", "env": {"FIXTURE": "1"}})

        await self.invoke_runner()
        self.assertEqual(self.native_run.await_args.args[1].permission_mode, "plan")

    async def test_ordinary_uif_mode_is_granted_once_for_exact_prepared_source(self):
        self.setUp(project="UIF")
        await self.prepare()
        await self.invoke_runner()
        self.assertEqual(self.native_run.await_args.args[1].permission_mode, "auto")
        await self.invoke_runner()
        self.assertEqual(self.native_run.await_args.args[1].permission_mode, "plan")

    async def test_ordinary_uif_refuses_foreign_source_and_changed_owner(self):
        self.setUp(project="UIF")
        self.record["selection"]["repo"] = "maldous/offmenu"
        await self.prepare()
        await self.invoke_runner()
        self.assertEqual(self.native_run.await_args.args[1].permission_mode, "plan")
        self.record["selection"]["repo"] = "maldous/uif"
        await self.prepare()
        self.owner.claimed.clear()
        await self.invoke_runner()
        self.assertEqual(self.native_run.await_args.args[1].permission_mode, "plan")

    async def test_wrong_lane_stage_or_claim_never_upgrades(self):
        for mutate in (
            lambda: setattr(self.owner, "project_name", "UIF"),
            lambda: self.owner._issue_current_state.__setitem__(self.issue.id, "review"),
            lambda: self.owner.claimed.clear(),
        ):
            with self.subTest(mutate=mutate):
                self.setUp()
                await self.prepare()
                mutate()
                await self.invoke_runner()
                self.assertEqual(self.native_run.await_args.args[1].permission_mode, "plan")
                self.assertEqual(self.native_run.await_args.args[3], "fixture prompt")

    async def test_changed_run_checkout_or_preparation_record_never_upgrades(self):
        cases = (
            lambda: self.owner._issue_state_runs.__setitem__(self.issue.id, 4),
            lambda: setattr(self.attempt, "workspace_path", str(self.workspace / "other")),
            lambda: self.publication._read_working_source.return_value.update({"run": 4}),
        )
        for mutate in cases:
            with self.subTest(mutate=mutate):
                self.setUp()
                await self.prepare()
                mutate()
                await self.invoke_runner()
                self.assertEqual(self.native_run.await_args.args[1].permission_mode, "plan")
                self.assertEqual(self.native_run.await_args.args[3], "fixture prompt")

    async def test_changed_linear_or_review_evidence_never_upgrades(self):
        cases = (
            ("linear state", lambda: setattr(self.issue, "state", "Blocked")),
            ("dependency", lambda: setattr(self.issue, "blocked_by", [SimpleNamespace(state="In Progress")])),
            ("human context", lambda: setattr(self.publication.human_context, "return_value", "changed-context")),
            ("source receipt", lambda: self.publication.working_source_readback.configure_mock(return_value="other-source")),
        )
        for name, mutate in cases:
            with self.subTest(name=name):
                self.setUp()
                await self.prepare()
                mutate()
                await self.invoke_runner()
                self.assertEqual(self.native_run.await_args.args[1].permission_mode, "plan")
                self.assertEqual(self.native_run.await_args.args[3], "fixture prompt")

    async def test_before_run_hook_never_receives_upgrade(self):
        await self.prepare()
        await self.invoke_runner(hooks=config.HooksConfig(before_run="fixture-hook"))
        self.assertEqual(self.native_run.await_args.args[1].permission_mode, "plan")
        self.assertEqual(self.native_run.await_args.args[3], "fixture prompt")

    async def test_marker_obeys_existing_core_limit_without_revoking_workspace_write(self):
        await self.prepare()
        marker = author_runner._effective_launch_declaration(self.issue, self.attempt, self.record)
        self.orchestrator.CODEX_MAX_PROMPT_CHARS = len(marker) + len("fixture prompt")
        await self.invoke_runner()
        self.assertEqual(self.native_run.await_args.args[1].permission_mode, "auto")
        self.assertEqual(self.native_run.await_args.args[3], marker + "fixture prompt")

        self.setUp()
        await self.prepare()
        marker = author_runner._effective_launch_declaration(self.issue, self.attempt, self.record)
        self.orchestrator.CODEX_MAX_PROMPT_CHARS = len(marker) + len("fixture prompt") - 1
        await self.invoke_runner()
        self.assertEqual(self.native_run.await_args.args[1].permission_mode, "auto")
        self.assertEqual(self.native_run.await_args.args[3], "fixture prompt")

    async def test_marker_escapes_html_comment_terminators_in_dynamic_source_fields(self):
        self.record["selection"].update({"ref": "refs/heads/x-->", "repo": "owner/<repo>"})
        await self.prepare()
        await self.invoke_runner()
        marker, prompt = self.native_run.await_args.args[3].split("\n\n", 1)
        self.assertEqual(prompt, "fixture prompt")
        self.assertNotIn("x-->", marker)
        self.assertIn(r"\u003e", marker)
        self.assertEqual(marker.count("-->"), 1)
        declaration = json.loads(marker.removeprefix(
            "<!-- stokowski:effective-launch ").removesuffix(" -->"))
        self.assertEqual(declaration["source_ref"], "refs/heads/x-->")
        self.assertEqual(declaration["source_repository"], "owner/<repo>")
