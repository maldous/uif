from dataclasses import asdict
import hashlib
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from unittest.mock import patch

from uif.stokowski_hosted_readonly import HostedReadOnlySender, VerifiedOpenRouterCompletion
from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
from uif.native_model_adapter import ModelResult, TurnKey, Unavailable, UnconfirmedTurn
from uif.stokowski_local_candidate_review import (
    AuthorArtifactBinding,
    LocalCandidateReview,
    ReviewContext,
    SourceFreeReceipt,
)
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.provider_pool import PoolRequest, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey

try:
    from stokowski import publication
    from stokowski import report as report_module
except ModuleNotFoundError as exc:
    if exc.name != "stokowski":
        raise
    publication = None


@unittest.skipUnless(publication is not None and os.getuid() == 1000, "Pinned Core and UID1000 required")
class LocalCandidateReviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        scratch = self.enterContext(tempfile.TemporaryDirectory())
        self.workspace = Path(scratch)

    async def test_approve(self):
        await self._review('approve')

    async def test_blocked(self):
        await self._review('blocked')

    async def test_budget(self):
        await self._review('budget')

    async def test_move(self):
        await self._review('move')

    async def test_stale(self):
        await self._review('stale')

    async def test_binding(self):
        await self._review('binding')

    async def test_source_free(self):
        await self._review('source-free')

    async def test_receipt_missing(self):
        await self._review('receipt-missing')

    async def test_same_provider(self):
        await self._review('same-provider')

    async def test_same_run(self):
        await self._review('same-run')

    async def test_non_codex(self):
        await self._review('non-codex')

    async def test_unsettled(self):
        await self._review('unsettled')

    async def test_wrong_lineage(self):
        await self._review('wrong-lineage')

    async def test_ordinary_same_account_verified_hosted_review(self):
        for case in ("shared-free", "shared-wrong-cost", "shared-wrong-uid"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as directory:
                self.workspace = Path(directory)
                await self._review(case)

    async def test_missing_account(self):
        await self._review('missing-account')

    async def _review(self, case):
        tmp_path = self.workspace

        def git(*args):
            env = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
            return subprocess.check_output(["git", *args], cwd=tmp_path, env=env, text=True).strip()

        git("init", "-q", "-b", "develop")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "user.name", "Fixture")
        shared = case.startswith("shared-")
        exact_author = "fixture/cobalt-20261201:free"
        exact_review = "fixture/topaz-20261202:free"
        now = time.time()
        author_offer = ExactOpenRouterOffer(
            exact_author, exact_author.removesuffix(":free"), "Fixture Upstream", "fixture-upstream",
            "author-eid", "author", "a" * 64, now, now + 60,
        )
        review_offer = ExactOpenRouterOffer(
            exact_review, exact_review.removesuffix(":free"), "Fixture Upstream", "fixture-upstream",
            "review-eid", "review", "b" * 64, now, now + 60,
        )
        repo = "maldous/uif" if shared else "example/fixture"
        origin = f"https://github.com/{repo}.git"
        git("remote", "add", "origin", origin)
        source = tmp_path / "recipe.txt"
        source.write_text("unchanged context\noriginal quantity\n")
        git("add", "recipe.txt")
        git("commit", "-qm", "baseline")
        baseline = git("rev-parse", "HEAD")
        git("update-ref", "refs/remotes/origin/develop", baseline)
        documentary = case in ("source-free", "receipt-missing")
        if not documentary:
            source.write_text("unchanged context\ncorrected quantity\n")
        issue = SimpleNamespace(id="00000000-0000-0000-0000-000000000003", identifier="UIF-FIXTURE", title="Correct quantity",
                                description="Keep the unchanged line.")
        comments = [{"id": "fixture-owner", "body": "Verify the original quantity."}]
        authority = {"role": "review", "repo": repo, "base": "develop", "origin": origin}
        actual_git = publication.git

        def checkpoint_git(path, *args):
            if args[0] == "ls-remote":
                return baseline + "\trefs/heads/develop"
            return actual_git(path, *args)

        with patch.dict(os.environ), patch.object(publication, "git", checkpoint_git):
            os.environ.pop("GIT_CONFIG_COUNT", None)
            if documentary:
                binding = publication.source_free_checkpoint(tmp_path, issue, 2, comments)
            else:
                binding = publication.checkpoint(tmp_path, issue, 2, authority, comments)
        scope = publication.scope(issue)
        artifact = b"Exact documentary candidate"
        key = LinearKey("00000000-0000-0000-0000-000000000001",
                        "00000000-0000-0000-0000-000000000002", issue.id)
        if shared:
            key = LinearKey("af4f493a-b39f-4eaf-a9b4-ed11debdf98c",
                            "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0", issue.id)
        author_client = "opencode" if shared or case == "non-codex" else "codex"
        author_route = ProviderRoute(
            "fixture-author", "openrouter" if shared else author_client, author_client,
            exact_author if shared else "fixture-author-model", "d" * 64,
            "a" * 64, "e" * 64, "f" * 64, key.workspace_id, key.project_id,
            authority["repo"], frozenset({"author"}),
        )
        review_route = ProviderRoute(
            "fixture-review", "openrouter" if shared else "llama.cpp",
            "opencode" if shared else "llama.cpp", exact_review if shared else "qwen3:8b", "d" * 64,
            "" if case == "missing-account" else ("a" if shared or case == "same-provider" else "b") * 64,
            "e" * 64, "f" * 64, key.workspace_id, key.project_id,
            authority["repo"], frozenset({"review"}),
        )
        request = PoolRequest(
            key, authority["repo"], hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest(),
            scope, "review-fixture", "candidate-review", "review", "new", (review_route.route_id,),
            author_account_sha256=author_route.account_sha256,
            author_model=author_route.model if shared else None,
            openrouter_author_credential_epoch_sha256=author_route.credential_epoch_sha256 if shared else None,
        )
        review_receipt = RouteAvailability(
            review_route, request, "available", 1, 10, "c" * 64, True, True, True,
            openrouter_offer=review_offer if shared else None,
        )
        author_run = 2 if case in ("same-run", "non-codex", "unsettled", "wrong-lineage") else 1
        settled = {
            "issue_id": issue.id, "identifier": issue.identifier, "scope_sha256": scope,
            "run": author_run, "state": "investigate", "kind": "worker", "target": "independent-review",
            "phase": "report-unknown" if case == "unsettled" else "complete",
            "report_posted": True, "session_id": "original-session",
            "provider_receipt": {
                "role": "author", "route_id": author_route.route_id,
                "client": author_route.client, "model": author_route.model,
                "invocation": "original-author-invocation", "session_id": "original-session",
            },
        }
        if shared:
            settled["provider_receipt"]["openrouter_offer"] = asdict(author_offer)
        receipt = SourceFreeReceipt(issue.id, scope, author_run, "original-author-invocation",
                                    hashlib.sha256(artifact).hexdigest(), artifact)
        lineage = AuthorArtifactBinding(
            "wrong-author" if case == "wrong-lineage" else "original-author-invocation",
            binding["invocation"], receipt.artifact_sha256 if documentary else binding["candidate"],
        )
        ctx = ReviewContext(issue, comments, authority, binding, settled, author_route,
                            review_receipt, lineage, receipt if case == "source-free" else None)
        turn = TurnKey(issue.id, "independent-review", 2, 0, "selected", review_route.client, review_route.model)
        stage = NativeStage(issue.id, issue.identifier, "independent-review", "review", 2, 0,
                            scope, "plan", tmp_path)
        checks = []
        calls = []

        async def current(_call):
            return ctx

        async def assert_current():
            checks.append(True)

        async def sender(call):
            calls.append(call)
            if documentary:
                self.assertIn(artifact.decode(), call.prompt)
                self.assertIn(receipt.artifact_sha256, call.prompt)
            else:
                self.assertIn("unchanged context", call.prompt)
                self.assertIn("original quantity", call.prompt)
                self.assertIn("corrected quantity", call.prompt)
                self.assertIn(baseline, call.prompt)
            if case == "move":
                git("switch", "-q", "develop")
            review = {
                "summary": "The sealed candidate addresses the requested quantity.",
                "verdict": "blocked" if case == "blocked" else "approve",
                "claims": [{"claim": "Corrected quantity", "evidence": "Text diff", "source": binding["candidate"]}],
                "routing": {
                    **binding, "scope": "full-original-issue", "scope_complete": True,
                    "remaining_human_decision": False, "unresolved_findings": [],
                },
            }
            if case == "binding":
                review["routing"]["candidate"] = baseline
            return ModelResult(call.turn, "actual-fixture-id", json.dumps(review))

        if case == "stale":
            publication.save(tmp_path, report_module.REPORT_PATH, {"summary": "stale"})

        call = ModelCall(turn, stage, "unused tool-oriented Core prompt", None, None, assert_current)
        async def verified_sender(call):
            result = await sender(call)
            identifier = "gen-actual-fixture"
            result = ModelResult(call.turn, identifier, result.text)
            return VerifiedOpenRouterCompletion(
                result,
                {"id": identifier, "model": exact_review, "provider": "Fixture Upstream",
                 "usage": {"cost": 0},
                 "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": result.text}}]},
                {"id": identifier, "model": review_offer.canonical, "provider_name": "Fixture Upstream",
                 "total_cost": 0.01 if case == "shared-wrong-cost" else 0},
                reviewer_uid=1000 if case == "shared-wrong-uid" else 883,
                repository_inaccessible=True, account_sha256=review_route.account_sha256,
                credential_epoch_sha256=review_route.credential_epoch_sha256,
            )

        invoke = LocalCandidateReview(
            publication, current, HostedReadOnlySender(review_route, "review", verified_sender, ordinary_offer=review_offer) if shared else sender,
            128 if case == "budget" else 8192,
        )
        if case in ("budget", "stale", "receipt-missing", "same-provider", "unsettled", "wrong-lineage", "missing-account"):
            with self.assertRaises(Unavailable):
                await invoke(call)
            self.assertFalse(calls)
        elif case in ("move", "binding", "shared-wrong-cost", "shared-wrong-uid"):
            with self.assertRaises(UnconfirmedTurn):
                await invoke(call)
            self.assertEqual(len(calls), 1)
        else:
            result = await invoke(call)
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(checks), 6 if shared else 4)
            report = report_module.load(tmp_path, result.text)
            self.assertEqual(report["verdict"], "blocked" if case == "blocked" else "approve")
            self.assertEqual(publication.full_accept(report, binding), case != "blocked")
            self.assertFalse((tmp_path / report_module.REPORT_PATH).exists())
