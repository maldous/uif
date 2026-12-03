from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from uif.native_model_adapter import Unavailable, UnconfirmedTurn
from uif.stokowski_github_publish_port import (
    CliResult,
    GitHubCliPublisher,
    RequiredCheck,
    RequiredChecks,
)
from uif.stokowski_native_git_publisher import (
    GitPublicationBinding,
    ProtectedGitPublicationRequest,
)


class FakeExecutor:
    def __init__(self, binding):
        self.binding = binding
        self.branch = False
        self.pr_state = None
        self.auto_merge = False
        self.repo_settings = {
            "full_name": binding.repo, "allow_auto_merge": True, "allow_merge_commit": True,
        }
        self.auto_merge_after_checks = False
        self.mergeable = "MERGEABLE"
        self.remote_candidate = binding.candidate
        self.fetch_url = f"https://github.com/{binding.repo}.git"
        self.push_url = self.fetch_url
        self.commands = []
        self.fault = None
        self.read_failure = False
        self.check_runs = [
            {
                "name": "offline-qualification",
                "app": {"slug": "github-actions"},
                "head_sha": binding.candidate,
                "status": "completed",
                "conclusion": "success",
            },
            {
                "name": "GitGuardian Security Checks",
                "app": {"slug": "gitguardian"},
                "head_sha": binding.candidate,
                "status": "completed",
                "conclusion": "success",
            },
        ]
        self.check_run_snapshots = None
        self.check_read_count = 0
        self.total_count_override = None

    @property
    def url(self):
        return f"https://github.com/{self.binding.repo}/pull/17"

    def result(self, value="", *, returncode=0, started=True):
        return CliResult(started, returncode, value, "")

    def pr(self):
        return {
            "number": 17,
            "url": self.url,
            "state": self.pr_state,
            "headRefOid": self.binding.candidate,
            "headRefName": self.binding.branch,
            "baseRefName": self.binding.base,
            "headRepository": {"nameWithOwner": self.binding.repo},
        }

    def apply(self, effect):
        if effect == "push":
            self.branch = True
        elif effect == "create":
            self.branch = True
            self.pr_state = "OPEN"
        elif effect == "merge":
            self.pr_state = "MERGED"

    async def __call__(self, command):
        argv = command.argv
        self.commands.append(argv)
        if self.read_failure and argv[:2] == ("gh", "api"):
            raise RuntimeError("read unavailable")
        if argv == ("git", "rev-parse", "HEAD"):
            return self.result(self.binding.candidate)
        if argv == ("git", "branch", "--show-current"):
            return self.result(self.binding.branch)
        if argv[:3] == ("git", "status", "--porcelain"):
            return self.result("")
        if argv == ("git", "remote", "get-url", "--all", "origin"):
            return self.result(self.fetch_url)
        if argv == ("git", "remote", "get-url", "--push", "--all", "origin"):
            return self.result(self.push_url)
        if argv == ("gh", "api", "--hostname", "github.com", "--method", "GET",
                    f"repos/{self.binding.repo}"):
            return self.result(json.dumps(self.repo_settings))
        if argv[:2] == ("gh", "api") and argv[2] == (
            f"repos/{self.binding.repo}/git/matching-refs/heads/"
            f"{self.binding.branch}"
        ):
            refs = []
            if self.branch:
                refs.append({
                    "ref": "refs/heads/" + self.binding.branch,
                    "object": {"sha": self.remote_candidate},
                })
            return self.result(json.dumps(refs))
        if argv[:2] == ("gh", "api") and argv[2] == (
            f"repos/{self.binding.repo}/commits/{self.binding.candidate}/"
            "check-runs?filter=latest&per_page=100"
        ):
            check_runs = self.check_runs
            if self.check_run_snapshots:
                check_runs = self.check_run_snapshots[min(
                    self.check_read_count, len(self.check_run_snapshots) - 1,
                )]
            self.check_read_count += 1
            if self.auto_merge_after_checks:
                self.auto_merge = True
            total_count = (
                len(check_runs)
                if self.total_count_override is None
                else self.total_count_override
            )
            return self.result(json.dumps({
                "total_count": total_count,
                "check_runs": check_runs,
            }))
        if argv[:3] == ("gh", "pr", "list"):
            return self.result(json.dumps([self.pr()] if self.pr_state else []))
        if argv[:3] == ("gh", "pr", "view"):
            value = self.pr()
            value.update({
                "isDraft": False,
                "mergeable": self.mergeable,
                "mergeStateStatus": "CLEAN" if self.mergeable == "MERGEABLE" else "UNKNOWN",
                "reviewDecision": "APPROVED",
                "autoMergeRequest": {"enabledAt": "fixture"} if self.auto_merge else None,
            })
            return self.result(json.dumps(value))

        effect = None
        if argv[:2] == ("git", "push"):
            effect = "push"
        elif argv[:3] == ("gh", "pr", "create"):
            effect = "create"
        elif argv[:3] == ("gh", "pr", "merge"):
            effect = "merge"
        if effect:
            if self.fault == (effect, "no-start"):
                return self.result(started=False, returncode=None)
            if self.fault == (effect, "lost-before"):
                raise TimeoutError("lost before destination")
            self.apply(effect)
            if self.fault == (effect, "lost-after"):
                raise TimeoutError("lost after destination")
            if self.fault == (effect, "nonzero-after"):
                return self.result("", returncode=1)
            return self.result(self.url if effect == "create" else "")
        raise AssertionError(f"unexpected command: {argv}")


class GitHubCliPublisherTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.workspace = Path(self.temporary.name).resolve()
        self.binding = GitPublicationBinding(
            "UIF-1", "issue-id", "independent-review", 3, "a" * 64,
            "b" * 40, "stokowski/uif-1-run-3", "maldous/uif", "develop",
            "git", "c" * 32, "d" * 40, "e" * 64,
        )
        self.request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, "f" * 32, "1" * 64, "absent",
            AsyncMock(),
        )
        self.assert_current = self.request.assert_current
        self.pause = AsyncMock()
        self.required = RequiredChecks(
            self.binding.repo,
            self.binding.base,
            self.binding.candidate,
            (
                RequiredCheck("offline-qualification", "github-actions"),
                RequiredCheck("GitGuardian Security Checks", "gitguardian"),
            ),
        )
        self.requirements = AsyncMock(return_value=self.required)

    def publisher(self, executor, *, polls=2, requirements=None):
        return GitHubCliPublisher(
            executor, self.requirements if requirements is None else requirements,
            pause=self.pause, poll_attempts=polls,
            poll_interval_seconds=0, timeout_seconds=30,
        )

    def writes(self, executor, effect):
        prefix = {
            "push": ("git", "push"),
            "create": ("gh", "pr", "create"),
            "merge": ("gh", "pr", "merge"),
        }[effect]
        return [argv for argv in executor.commands if argv[:len(prefix)] == prefix]

    async def test_absent_candidate_uses_one_normal_protected_path(self):
        executor = FakeExecutor(self.binding)

        receipt = await self.publisher(executor)(self.request)

        self.assertEqual(receipt.binding, self.binding)
        self.assertEqual(receipt.operation, self.request.operation)
        self.assertEqual(receipt.pr_url, executor.url)
        for effect in ("push", "create", "merge"):
            self.assertEqual(len(self.writes(executor, effect)), 1)
        push = self.writes(executor, "push")[0]
        self.assertEqual(push, (
            "git", "push", "origin",
            f"{self.binding.candidate}:refs/heads/{self.binding.branch}",
        ))
        merge = self.writes(executor, "merge")[0]
        self.assertIn("--match-head-commit", merge)
        self.assertIn(self.binding.candidate, merge)
        self.assertIn("--auto", merge)
        self.assertIn("--merge", merge)
        self.assertNotIn("--admin", merge)
        self.assertFalse(any("force" in item for item in push))
        self.assertEqual(self.assert_current.await_count, 3)
        self.assertIn(
            ("git", "remote", "get-url", "--all", "origin"), executor.commands
        )
        self.assertIn(
            ("git", "remote", "get-url", "--push", "--all", "origin"),
            executor.commands,
        )
        health_reads = [argv for argv in executor.commands if argv[:3] == ("gh", "pr", "view")]
        self.assertEqual(len(health_reads), 2)
        self.assertIn("reviewDecision", health_reads[0][-1])
        self.assertNotIn("statusCheckRollup", health_reads[0][-1])
        self.assertIn(
            (
                "gh", "api",
                f"repos/{self.binding.repo}/commits/{self.binding.candidate}/"
                "check-runs?filter=latest&per_page=100",
            ),
            executor.commands,
        )
        self.assertEqual(self.requirements.await_count, 4)

    async def test_auto_merge_disabled_uses_one_normal_protected_merge(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        executor.pr_state = "OPEN"
        executor.repo_settings["allow_auto_merge"] = False
        # A lost acknowledgement after the effect still settles by readback.
        executor.fault = ("merge", "lost-after")
        receipt = await self.publisher(executor)(
            replace(self.request, observation="open"),
        )
        self.assertEqual(receipt.pr_url, executor.url)
        self.assertEqual(self.writes(executor, "merge"), [(
            "gh", "pr", "merge", executor.url, "--repo", self.binding.repo,
            "--merge", "--match-head-commit", self.binding.candidate,
        )])
        self.assertEqual(self.writes(executor, "push"), [])
        self.assertEqual(self.writes(executor, "create"), [])

    async def test_unverified_repository_settings_prevent_merge(self):
        for invalid in ({"full_name": "other/repo"}, {"allow_auto_merge": None},
                        {"allow_auto_merge": "false"}, {"allow_merge_commit": False}):
            with self.subTest(invalid=invalid):
                executor = FakeExecutor(self.binding)
                executor.branch = True
                executor.pr_state = "OPEN"
                executor.repo_settings.update(invalid)
                with self.assertRaises(Unavailable):
                    await self.publisher(executor)(replace(self.request, observation="open"))
                self.assertEqual(self.writes(executor, "merge"), [])

    async def test_auto_merge_visible_after_checks_is_existing_original(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        executor.pr_state = "OPEN"
        executor.auto_merge_after_checks = True
        executor.repo_settings["allow_auto_merge"] = False
        with self.assertRaises(UnconfirmedTurn):
            await self.publisher(executor)(replace(self.request, observation="open"))
        self.assertEqual(self.writes(executor, "merge"), [])
        self.assertFalse(any(argv[-1] == f"repos/{self.binding.repo}"
                             for argv in executor.commands if argv[:2] == ("gh", "api")))

    async def test_unmounted_requirements_refuse_before_any_effect(self):
        executor = FakeExecutor(self.binding)
        publisher = GitHubCliPublisher(
            executor, None, pause=self.pause, poll_attempts=2,
            poll_interval_seconds=0, timeout_seconds=30,
        )

        with self.assertRaises(Unavailable):
            await publisher(self.request)

        self.assertEqual(self.writes(executor, "push"), [])
        self.assertEqual(self.writes(executor, "create"), [])
        self.assertEqual(self.writes(executor, "merge"), [])
        self.assert_current.assert_not_awaited()

    async def test_requirements_are_bound_to_exact_repository_base_and_candidate(self):
        executor = FakeExecutor(self.binding)
        invalid = RequiredChecks(
            self.binding.repo, self.binding.base, "0" * 40,
            self.required.checks,
        )
        requirements = AsyncMock(return_value=invalid)

        with self.assertRaises(Unavailable):
            await self.publisher(executor, requirements=requirements)(self.request)

        self.assertEqual(self.writes(executor, "push"), [])
        self.assertEqual(self.writes(executor, "create"), [])
        self.assertEqual(self.writes(executor, "merge"), [])
        self.assert_current.assert_not_awaited()

    async def test_exact_head_checks_must_uniquely_succeed_from_trusted_apps(self):
        for case in (
            "missing",
            "wrong-app",
            "wrong-head",
            "pending",
            "failure",
            "duplicate",
            "truncated",
        ):
            with self.subTest(case=case):
                executor = FakeExecutor(self.binding)
                executor.branch = True
                executor.pr_state = "OPEN"
                if case == "missing":
                    executor.check_runs = executor.check_runs[1:]
                elif case == "wrong-app":
                    executor.check_runs[0] = {
                        **executor.check_runs[0], "app": {"slug": "untrusted"},
                    }
                elif case == "wrong-head":
                    executor.check_runs[0] = {
                        **executor.check_runs[0], "head_sha": "0" * 40,
                    }
                elif case == "pending":
                    executor.check_runs[0] = {
                        **executor.check_runs[0],
                        "status": "in_progress", "conclusion": None,
                    }
                elif case == "failure":
                    executor.check_runs[0] = {
                        **executor.check_runs[0], "conclusion": "failure",
                    }
                elif case == "duplicate":
                    executor.check_runs.append(dict(executor.check_runs[0]))
                elif case == "truncated":
                    executor.total_count_override = len(executor.check_runs) + 1
                assert_current = AsyncMock()
                request = ProtectedGitPublicationRequest(
                    self.workspace, self.binding, self.request.operation,
                    self.request.record_sha256, "open", assert_current,
                )

                with self.assertRaises(Unavailable):
                    await self.publisher(executor)(request)

                self.assertEqual(self.writes(executor, "merge"), [])
                assert_current.assert_not_awaited()

    async def test_new_pr_waits_for_pending_exact_checks_then_merges_once(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        pending = [dict(row) for row in executor.check_runs]
        pending[0] = {
            **pending[0], "status": "in_progress", "conclusion": None,
        }
        executor.check_run_snapshots = [pending, executor.check_runs]
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "branch-present", self.assert_current,
        )

        receipt = await self.publisher(executor, polls=3)(request)

        self.assertEqual(receipt.pr_url, executor.url)
        self.assertEqual(self.writes(executor, "push"), [])
        self.assertEqual(len(self.writes(executor, "create")), 1)
        self.assertEqual(len(self.writes(executor, "merge")), 1)
        self.assertEqual(executor.check_read_count, 2)
        self.pause.assert_awaited_once_with(0)
        self.assertEqual(self.assert_current.await_count, 2)

    async def test_new_pr_pending_check_deadline_preserves_original_without_replay(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        executor.check_run_snapshots = [[]]
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "branch-present", self.assert_current,
        )

        with self.assertRaises(UnconfirmedTurn):
            await self.publisher(executor, polls=2)(request)

        self.assertEqual(len(self.writes(executor, "create")), 1)
        self.assertEqual(self.writes(executor, "merge"), [])
        self.assertEqual(executor.check_read_count, 2)
        self.assertEqual(self.pause.await_count, 1)

    async def test_requirements_cannot_change_before_pr_creation(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        changed = RequiredChecks(
            self.binding.repo, self.binding.base, self.binding.candidate,
            (RequiredCheck("offline-qualification", "github-actions"),),
        )
        requirements = AsyncMock(side_effect=[self.required, changed])
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "branch-present", self.assert_current,
        )

        with self.assertRaises(Unavailable):
            await self.publisher(executor, requirements=requirements)(request)

        self.assertEqual(self.writes(executor, "create"), [])
        self.assert_current.assert_not_awaited()

    async def test_requirements_cannot_change_between_admission_and_merge(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        executor.pr_state = "OPEN"
        changed = RequiredChecks(
            self.binding.repo, self.binding.base, self.binding.candidate,
            (RequiredCheck("offline-qualification", "github-actions"),),
        )
        requirements = AsyncMock(side_effect=[self.required, changed])
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "open", self.assert_current,
        )

        with self.assertRaises(Unavailable):
            await self.publisher(executor, requirements=requirements)(request)

        self.assertEqual(self.writes(executor, "merge"), [])
        self.assert_current.assert_not_awaited()

    async def test_requirements_are_rechecked_after_check_poll_before_merge(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        executor.pr_state = "OPEN"
        changed = RequiredChecks(
            self.binding.repo, self.binding.base, self.binding.candidate,
            (RequiredCheck("offline-qualification", "github-actions"),),
        )
        requirements = AsyncMock(
            side_effect=[self.required, self.required, changed],
        )
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "open", self.assert_current,
        )

        with self.assertRaises(Unavailable):
            await self.publisher(executor, requirements=requirements)(request)

        self.assertEqual(executor.check_read_count, 1)
        self.assertEqual(self.writes(executor, "merge"), [])
        self.assert_current.assert_not_awaited()

    async def test_existing_auto_merge_with_unavailable_checks_requires_reconciliation(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        executor.pr_state = "OPEN"
        executor.auto_merge = True
        executor.check_runs = []
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "open", self.assert_current,
        )

        with self.assertRaises(UnconfirmedTurn):
            await self.publisher(executor)(request)

        self.assertEqual(self.writes(executor, "merge"), [])
        self.assert_current.assert_not_awaited()

    async def test_each_lost_response_continues_only_from_exact_readback(self):
        for effect in ("push", "create", "merge"):
            with self.subTest(effect=effect):
                executor = FakeExecutor(self.binding)
                executor.fault = (effect, "lost-after")
                receipt = await self.publisher(executor)(self.request)
                self.assertEqual(receipt.pr_url, executor.url)
                self.assertEqual(len(self.writes(executor, effect)), 1)

    async def test_absence_after_uncertain_push_is_a_hold_not_retry_permission(self):
        executor = FakeExecutor(self.binding)
        executor.fault = ("push", "lost-before")

        with self.assertRaisesRegex(UnconfirmedTurn, "same-operation reconciliation"):
            await self.publisher(executor)(self.request)

        self.assertEqual(len(self.writes(executor, "push")), 1)
        self.assertEqual(self.writes(executor, "create"), [])
        self.assertEqual(self.writes(executor, "merge"), [])

    async def test_missing_pr_after_uncertain_create_is_never_replayed(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        executor.fault = ("create", "lost-before")
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "branch-present", self.assert_current,
        )

        with self.assertRaises(UnconfirmedTurn):
            await self.publisher(executor)(request)

        self.assertEqual(len(self.writes(executor, "create")), 1)
        self.assertEqual(self.writes(executor, "merge"), [])

    async def test_open_pr_with_existing_auto_merge_polls_without_duplicate_write(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        executor.pr_state = "OPEN"
        executor.auto_merge = True
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "open", self.assert_current,
        )

        with self.assertRaisesRegex(UnconfirmedTurn, "same-operation reconciliation"):
            await self.publisher(executor, polls=2)(request)

        self.assertEqual(self.writes(executor, "merge"), [])
        self.assertEqual(self.writes(executor, "push"), [])
        self.assertEqual(self.writes(executor, "create"), [])

    async def test_merge_lost_without_effect_polls_bounded_and_never_retries(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        executor.pr_state = "OPEN"
        executor.fault = ("merge", "lost-before")
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "open", self.assert_current,
        )

        with self.assertRaises(UnconfirmedTurn):
            await self.publisher(executor, polls=2)(request)

        self.assertEqual(len(self.writes(executor, "merge")), 1)
        self.assertEqual(self.pause.await_count, 1)

    async def test_positive_no_start_and_pre_effect_read_failure_are_unavailable(self):
        executor = FakeExecutor(self.binding)
        executor.fault = ("push", "no-start")
        with self.assertRaises(Unavailable):
            await self.publisher(executor)(self.request)
        self.assertEqual(len(self.writes(executor, "push")), 1)
        self.assertEqual(self.writes(executor, "create"), [])

        executor = FakeExecutor(self.binding)
        executor.read_failure = True
        with self.assertRaises(Unavailable):
            await self.publisher(executor)(self.request)
        self.assertEqual(self.writes(executor, "push"), [])

    async def test_remote_candidate_drift_refuses_before_any_write(self):
        executor = FakeExecutor(self.binding)
        executor.branch = True
        executor.remote_candidate = "0" * 40
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "branch-present", self.assert_current,
        )

        with self.assertRaises(Unavailable):
            await self.publisher(executor)(request)

        self.assertEqual(self.writes(executor, "push"), [])
        self.assertEqual(self.writes(executor, "create"), [])
        self.assertEqual(self.writes(executor, "merge"), [])

    async def test_effective_push_url_drift_refuses_before_any_write(self):
        executor = FakeExecutor(self.binding)
        executor.push_url = "https://github.com/another/repository.git"

        with self.assertRaises(Unavailable):
            await self.publisher(executor)(self.request)

        self.assertEqual(self.writes(executor, "push"), [])
        self.assertEqual(self.writes(executor, "create"), [])
        self.assertEqual(self.writes(executor, "merge"), [])
        self.assert_current.assert_not_awaited()

    async def test_core_observation_may_advance_but_never_regress(self):
        executor = FakeExecutor(self.binding)
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "open", self.assert_current,
        )

        with self.assertRaises(Unavailable):
            await self.publisher(executor)(request)

        self.assertEqual(self.writes(executor, "push"), [])
        self.assertEqual(self.writes(executor, "create"), [])
        self.assertEqual(self.writes(executor, "merge"), [])
        self.assert_current.assert_not_awaited()

    async def test_custody_lost_during_fresh_ask_prevents_write(self):
        executor = FakeExecutor(self.binding)

        async def lost_after_remote_read():
            self.assertTrue(any(
                argv[:3] == ("gh", "pr", "list") for argv in executor.commands
            ))
            raise RuntimeError("owner moved")

        assert_current = AsyncMock(side_effect=lost_after_remote_read)
        request = ProtectedGitPublicationRequest(
            self.workspace, self.binding, self.request.operation,
            self.request.record_sha256, "absent", assert_current,
        )

        with self.assertRaises(Unavailable):
            await self.publisher(executor)(request)

        assert_current.assert_awaited_once()
        self.assertEqual(self.writes(executor, "push"), [])
        self.assertEqual(self.writes(executor, "create"), [])
        self.assertEqual(self.writes(executor, "merge"), [])

    async def test_existing_exact_outcomes_do_not_duplicate_effects(self):
        for state in ("branch-present", "open", "merged"):
            with self.subTest(state=state):
                executor = FakeExecutor(self.binding)
                executor.branch = True
                if state in {"open", "merged"}:
                    executor.pr_state = state.upper()
                request = ProtectedGitPublicationRequest(
                    self.workspace, self.binding, self.request.operation,
                    self.request.record_sha256,
                    "open" if state == "merged" else state,
                    self.assert_current,
                )
                receipt = await self.publisher(executor)(request)
                self.assertEqual(receipt.pr_url, executor.url)
                self.assertEqual(self.writes(executor, "push"), [])
                self.assertEqual(len(self.writes(executor, "create")),
                                 1 if state == "branch-present" else 0)
                self.assertEqual(len(self.writes(executor, "merge")),
                                 1 if state in {"branch-present", "open"} else 0)
