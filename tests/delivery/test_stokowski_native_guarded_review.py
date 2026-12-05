from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, patch

from uif.effect_authority import AuthorityIdentity
from uif.native_model_adapter import TurnKey, UnconfirmedTurn
from uif.provider_pool import PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody
from uif.stokowski_native_guarded_review import (
    GuardedNativeReviewPort, GuardedNativeReviewRequest, GuardedNativeReviewResult,
    GuardedNativeReviewState, bind_guarded_native_review_worker, reserve_guarded_native_review,
)
from uif.stokowski_native_git_publisher import register_native_git_publication
from uif.stokowski_native_provider_runner import ModelCall, NativeIssueObservation, NativeReviewReservation, NativeStage

try:
    from stokowski import publication
except ModuleNotFoundError as error:
    if error.name != "stokowski":
        raise
    publication = None


class GuardedNativeReviewTests(IsolatedAsyncioTestCase):
    issue_id = "00000000-0000-4000-8000-000000000003"
    model = "gpt-6.1-sol"
    profile = "f" * 64
    account = "b" * 64

    def worker(self, directory, evaluate, terminal):
        custody = ReviewCustody(directory, AuthorityIdentity("fixture", "a" * 64, "a" * 64, "reviewer"),
                                883, 1000)
        module = "uif.stokowski_native_guarded_review"
        self.enterContext(patch(module + ".os", SimpleNamespace(geteuid=lambda: 883)))
        self.enterContext(patch(module + ".read_registered_guarded_profile",
                                return_value=SimpleNamespace(model=self.model)))
        self.enterContext(patch(module + ".verify_registered_guarded_runner"))
        return bind_guarded_native_review_worker(
            custody, self.profile, reviewer_account_sha256=self.account, host_runner=object(),
            assert_current=AsyncMock(), evaluate=evaluate, observe_terminal=terminal,
        )

    async def test_unacknowledged_attempt_is_observed_after_reopening_without_a_second_send(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        prompt = "fixture only"
        turn = TurnKey(self.issue_id, "independent-review", 8, 1, "4" * 32, "codex", self.model)
        request = GuardedNativeReviewRequest(turn, "a" * 64, "b" * 64, "c" * 64, "d" * 40,
                                             "author-1", self.profile, self.account,
                                             sha256(prompt.encode()).hexdigest())
        terminal = AsyncMock(return_value=None)
        evaluate = AsyncMock(side_effect=OSError("lost reply"))
        submit, observe = self.worker(directory, evaluate, terminal)
        self.assertIsNone(await observe(request))
        with self.assertRaises(OSError):
            await submit(request, prompt)
        reopened_submit, reopened_observe = self.worker(directory, evaluate, terminal)
        self.assertIs(await reopened_observe(request), GuardedNativeReviewState.PENDING)
        await reopened_submit(request, prompt)
        switched = replace(request, turn=replace(turn, invocation="5" * 32))
        with self.assertRaises(UnconfirmedTurn):
            await reopened_submit(switched, prompt)
        evaluate.assert_awaited_once()
        terminal.return_value = GuardedNativeReviewResult(request, "reviewer-1", '{"fixture":true}')
        self.assertEqual(await reopened_observe(request), terminal.return_value)
        terminal.reset_mock()
        self.assertEqual(await observe(request), terminal.return_value)
        terminal.assert_not_awaited()

    @skipUnless(publication, "requires pinned installed Native Core")
    async def test_full_report_crosses_the_real_git_publication_boundary(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        env = {"PATH": "/usr/bin:/bin", "HOME": str(root),
               "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
               "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        def git(*args):
            return subprocess.check_output(["/usr/bin/git", *args], cwd=root, env=env, text=True).strip()

        git("init", "-q", "--initial-branch=fixture")
        origin = "https://github.com/maldous/uif.git"
        git("remote", "add", "origin", origin)
        (root / "proof.md").write_text("baseline\n")
        git("add", "proof.md")
        git("commit", "-qm", "baseline")
        baseline = git("rev-parse", "HEAD")
        git("update-ref", "refs/remotes/origin/develop", baseline)
        (root / "proof.md").write_text("reviewed change\n")
        git("commit", "-qam", "candidate")
        candidate = git("rev-parse", "HEAD")

        issue = NativeIssueObservation(self.issue_id, "UIF-1", "In Progress", "Review fixture", "")
        scope = publication.scope(issue)
        stage = NativeStage(issue.id, issue.identifier, "independent-review", "review", 3, 0, scope, "plan", root)
        binding = {
            "issue": issue.identifier, "issue_id": issue.id, "state": stage.stage,
            "run": stage.run, "scope_sha256": scope, "candidate": candidate,
            "branch": "fixture", "repo": "maldous/uif", "base": "develop", "kind": "git",
            "invocation": "e" * 32, "integration_baseline": baseline,
            "human_context_sha256": publication.human_context([]),
        }
        (root / ".stokowski").mkdir()
        (root / publication.BINDING).write_text(json.dumps(binding))
        author = {"issue_id": issue.id, "identifier": issue.identifier, "state": "investigate",
                  "run": 3, "scope_sha256": scope, "kind": "worker", "phase": "complete",
                  "target": "independent-review", "report_posted": True, "session_id": "stock-author",
                  "report": {"routing": {"issue": issue.identifier, "state": "investigate", "run": 3}}}
        authority = {"role": "review", "repo": "maldous/uif", "base": "develop", "origin": origin}
        current = AsyncMock()
        review = NativeReviewReservation(stage, issue, json.dumps(binding).encode(), b"[]",
                                         json.dumps(authority).encode(), json.dumps(author).encode(),
                                         binding["human_context_sha256"], current)
        workspace, project = ("00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002")
        route = ProviderRoute("guarded-review", "codex", "codex", self.model, "a" * 64,
                              self.account, "c" * 64, "d" * 64, workspace, project, "maldous/uif", frozenset({"review"}))
        turn = TurnKey(issue.id, stage.stage, stage.run, stage.attempt, "1" * 32, "codex", self.model)
        pool = PoolRequest(LinearKey(workspace, project, issue.id), "maldous/uif",
                           sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest(), scope,
                           turn.invocation, "ordinary-software", "review", "new", (route.route_id,),
                           author_account_sha256="e" * 64)
        offer = RouteAvailability(route, pool, "available", 1, 3, "a" * 64, True, True, True)
        choice = PoolSelection(route, offer, None)
        complete = {"summary": "Checked the exact candidate", "verdict": "approve",
                    "claims": [{"claim": "File changed", "evidence": "Exact diff", "source": "proof.md"}],
                    "routing": {**binding, "scope": "full-original-issue", "scope_complete": True,
                                "unresolved_findings": [], "remaining_human_decision": False}}
        terminal = AsyncMock(return_value=GuardedNativeReviewState.PENDING)
        submit = AsyncMock()
        port = GuardedNativeReviewPort(route, self.profile, submit, terminal)
        sender = await reserve_guarded_native_review(publication, stage, choice, review, port)
        call = ModelCall(turn, stage, "unused", None, None, current)
        with self.assertRaises(UnconfirmedTurn):
            await sender.invoke(call)
        submit.assert_not_awaited()
        terminal.reset_mock()
        submit.side_effect = OSError("acknowledgment lost")
        responses = iter((None, True))
        terminal.side_effect = lambda request: (
            GuardedNativeReviewResult(request, "reviewer-1", json.dumps(complete)) if next(responses) else None
        )
        result = await sender.invoke(call)
        submit.assert_awaited_once()
        report = json.loads(result.text.splitlines()[1])
        self.assertTrue(publication.full_accept(report, binding))

        intent = {"binding": binding, "operation": "2" * 32}
        record = {"binding": binding, "accepted_review": report, "publication_intent": intent}
        publisher = SimpleNamespace(
            RECORD=publication.RECORD, read=lambda *_: record,
            full_accept=publication.full_accept, clean_head=publication.clean_head,
        )
        registered = register_native_git_publication(
            replace(stage, stage="publish", role="publish", permission_mode="workspace-write"),
            runner="github", model="protected-native-git", publication=publisher,
        )
        self.assertEqual(registered.binding.candidate, candidate)
        complete["routing"]["candidate"] = "4" * 40
        submit.reset_mock()
        terminal.side_effect = lambda request: GuardedNativeReviewResult(request, "reviewer-1", json.dumps(complete))
        with self.assertRaises(UnconfirmedTurn):
            await sender.invoke(call)
        submit.assert_not_awaited()
