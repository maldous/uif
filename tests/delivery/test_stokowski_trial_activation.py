from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from uif.native_model_adapter import OpenCodeProcess, Unavailable
from uif.provider_pool import ProviderRoute
from uif.stokowski_github_publisher_runtime import GitHubPublisherExecutionBinding
from uif.stokowski_native_git_publisher import GitPublicationBinding, ProtectedGitPublicationRequest
from uif.stokowski_native_provider_runner import ModelCall, NativeRunner, NativeStage
from uif.stokowski_trial_activation import (
    TrialPublisherCustody, bind_trial_core_observer, bind_trial_publisher_custody, bind_trial_source_authority,
)
from uif.stokowski_trial_author_transport import TrialAuthorEndpoint


class TrialActivationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.workspace = Path("/fixture/workspace")
        self.endpoint = TrialAuthorEndpoint(Path("/fixture/author.sock"), 0, 1000, "00000000-0000-4000-8000-000000000003", "a" * 64)
        self.author = ProviderRoute("author", "openrouter", "opencode", "free:free",
                                    *("b" * 64 for _ in range(4)),
                                    "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002", "maldous/uif", frozenset({"author"}))
        self.publisher = GitHubPublisherExecutionBinding(
            1000, Path("/fixture"), Path("/home/user"), "/usr/bin", Path("/usr/bin/git"), "1" * 64,
            Path("/usr/local/bin/gh"), "2" * 64, Path("/fixture/config"), "3" * 64, "4" * 64,
        )
        self.binding = TrialPublisherCustody(self.endpoint, self.workspace, self.author, self.publisher)
        self.stage = NativeStage("00000000-0000-4000-8000-000000000003", "FIX-1", "investigate", "author", 1, 0,
                                 "a" * 64, "plan", self.workspace)

    async def test_observer_selects_exact_prepared_author_and_preserves_other_work(self):
        def route(role):
            return replace(self.author, route_id=role, roles=frozenset({role}))

        record = {"issue_id": "00000000-0000-4000-8000-000000000003", "run": 1, "scope_sha256": "a" * 64, "phase": "prepared",
                  "selection": {"repo": "maldous/uif", "ref": "refs/heads/develop", "commit": "b" * 40}}
        publication = SimpleNamespace(WORKING_SOURCE=Path(".stokowski/working-source.json"),
                                      read=lambda *_: record)
        with patch("uif.stokowski_trial_original.read_settlement", return_value={}):
            observe = bind_trial_core_observer(self.binding, route("review"), route("publish"), publication)
            result = await observe(self.stage)
            self.assertEqual(result.enrolled_routes, (self.author,))
            self.assertEqual(result.request.route_ids, ("author",))
            self.assertIs(await observe(replace(self.stage, issue_id="other")), NativeRunner.CONFIGURED)
            self.assertIsNone(await observe(replace(self.stage, run=2)))

    async def test_author_scope_requires_current_prepared_source(self):
        record = {
            "issue_id": self.stage.issue_id, "run": self.stage.run,
            "scope_sha256": self.stage.scope_sha256, "phase": "prepared",
            "selection": {"repo": "maldous/uif", "ref": "refs/heads/develop", "commit": "b" * 40},
        }
        publication = SimpleNamespace(WORKING_SOURCE=object(), read=lambda *_: record)
        turn = SimpleNamespace(issue_id=self.stage.issue_id, run=self.stage.run,
                               attempt=self.stage.attempt, invocation="7" * 32)
        fence = AsyncMock()
        call = ModelCall(turn, self.stage, "", None, None, fence)
        authorize = bind_trial_source_authority(self.binding, publication)
        authority = await authorize(call)
        self.assertEqual(authority.source_base_commit, "b" * 40)
        self.assertEqual(authority.approved_paths, ("docs/agents/delivery-continuation.md",))
        self.assertEqual(authority.operation, turn.invocation)
        self.assertEqual(fence.await_count, 2)
        record["run"] += 1
        with self.assertRaises(Unavailable):
            await authorize(call)

    async def test_publisher_custody_requires_same_terminal_author(self):
        accepted = GitPublicationBinding(
            "FIX-1", "00000000-0000-4000-8000-000000000003", "independent-review", 1, "a" * 64, "c" * 40,
            "stokowski/fix-1", "maldous/uif", "develop", "git", "d" * 32, "e" * 40, "f" * 64,
        )
        request = ProtectedGitPublicationRequest(
            self.workspace, accepted, "9" * 32, "8" * 64, "open", AsyncMock(),
        )
        retained = {"run": 1, "attempt": 0, "disposition": "complete",
                    "intent": {"invocation": "7" * 32}}
        terminal = AsyncMock(return_value=OpenCodeProcess(True, 0, "", ""))
        metadata = SimpleNamespace(git_directory_device=1, git_directory_inode=2,
                                   config_device=1, config_inode=3, config_sha256="6" * 64)
        prefix = "uif.stokowski_trial_activation"
        with (
            patch(prefix + ".bind_trial_author_client", return_value=terminal),
            patch(prefix + ".original_for_stage", return_value=retained),
            patch(prefix + "._ordinary_git_metadata", return_value=metadata),
        ):
            custody = bind_trial_publisher_custody(self.binding, object())
            receipt = await custody(request)
            self.assertTrue(receipt.exclusive_publisher)
            self.assertEqual(receipt.config_inode, 3)
            self.assertEqual(terminal.await_args.args[0].invocation, "7" * 32)
            terminal.return_value = OpenCodeProcess(True, 1, "", "")
            with self.assertRaises(Unavailable):
                await custody(request)

    async def test_fresh_assessment_reserves_local_sender_for_exact_attempt(self):
        from uif.stokowski_llamacpp_sender import LlamaCppSender
        from uif.stokowski_trial_assessment import bind_trial_assessment

        release = SimpleNamespace(
            assessment_source_commit="b" * 40, issue_id=self.stage.issue_id,
            scope_sha256=self.stage.scope_sha256, opencode=SimpleNamespace(workspace=self.workspace),
            ports=SimpleNamespace(reviewer=SimpleNamespace(
                sender=LlamaCppSender("127.0.0.1", 18969, "qwen3:8b", "review", 2048, 60),
            )),
        )
        stage = replace(self.stage, stage="assess", role="assess", run=6)
        ready = AsyncMock(return_value=True)
        reserve = bind_trial_assessment(release, ready)
        self.assertIsNone(await reserve(replace(stage, run=5)))
        self.assertIsNone(await reserve(replace(stage, attempt=1)))
        self.assertIs(await reserve(replace(stage, issue_id="another")), NativeRunner.CONFIGURED)
        ready.assert_not_awaited()
        selected = await reserve(stage)
        self.assertEqual((selected.client, selected.model), ("llama.cpp", "qwen3:8b"))
        ready.return_value = False
        self.assertIsNone(await reserve(stage))
        ready.return_value = True
        import json
        from uif.native_model_adapter import ModelResult, UnconfirmedTurn

        turn = SimpleNamespace(invocation=selected.invocation)
        fence = AsyncMock()
        call = ModelCall(turn, stage, "read-only intake", None, None, fence)
        routing = {"issue": stage.issue_identifier, "state": "assess", "run": 6,
                   "working_source": {"repo": "maldous/uif", "ref": "refs/heads/develop",
                                      "commit": "b" * 40}}
        report = {"verdict": "approve", "routing": routing}
        with patch.object(LlamaCppSender, "__call__", new_callable=AsyncMock) as local:
            local.return_value = ModelResult(turn, "original-session", json.dumps(report))
            with self.assertRaises(UnconfirmedTurn):
                await selected.invoke(call)
            report["summary"] = "Read-only source selection checked."
            local.return_value = ModelResult(turn, "original-session", json.dumps(report))
            accepted = await selected.invoke(call)
            self.assertEqual(json.loads(accepted.text[8:-4]), report)
            self.assertEqual(fence.await_count, 4)
            routing["run"] = 5
            local.return_value = ModelResult(turn, "original-session", json.dumps(report))
            with self.assertRaises(UnconfirmedTurn):
                await selected.invoke(call)
