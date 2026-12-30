"""Offline protected-route qualification for a separate public project."""

from copy import deepcopy
from dataclasses import replace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from test_publisher import GitHubFixture, allow_submission, oid
from uif.publisher import (
    GitHubPublisher,
    PublicationBlocked,
    PublicationPending,
    TrustedCheck,
    project_rules_digest,
)


_CONTEXTS = (
    ("Source assurance", "source.yml", "engineering"),
    ("Linux fixture tests", "source.yml", None),
    ("Windows fixture tests", "source.yml", None),
    ("macOS fixture tests", "source.yml", None),
    ("Toolchain security", "security.yml", None),
    ("CodeQL security and quality", "security.yml", "security"),
    ("Hosted quality", "quality.yml", None),
    ("SDK qualification", "sdk.yml", None),
)


class ProjectFixture(GitHubFixture):
    def __init__(self):
        super().__init__()
        workflows = {}
        for _, filename, _ in _CONTEXTS:
            if filename not in workflows:
                workflows[filename] = (len(workflows) + 100, f".github/workflows/{filename}", oid())
        self.project_checks = tuple(
            TrustedCheck(context, 15368, *workflows[filename], purpose=purpose)
            for context, filename, purpose in _CONTEXTS
        )
        self.actor += "[bot]"
        self._app_auth = True
        self.pr["user"] = {"login": self.actor, "type": "Bot"}
        self.global_rules[2]["parameters"].update(
            allowed_merge_methods=["merge", "squash", "rebase"],
            dismiss_stale_reviews_on_push=True,
            require_extra_approval_for_unattributed_changes=False,
            required_reviewers=[],
        )
        self.global_rules[3]["parameters"]["required_status_checks"] = [
            {"context": binding.context, "integration_id": binding.app_id}
            for binding in self.project_checks
        ]
        self.global_rules.append({"type": "code_scanning", "parameters": {
            "code_scanning_tools": [{
                "tool": "CodeQL", "alerts_threshold": "all", "security_alerts_threshold": "all",
            }],
        }})
        self.ruleset["rules"] = deepcopy(self.global_rules)
        self.policy = replace(self.policy, actor=self.actor, checks=self.project_checks,
                              project_rules_sha256=project_rules_digest(self.effective_rules()))
        self.workflow_blobs = {
            (path, sha): blob
            for _, path, blob in workflows.values()
            for sha in (self.base, self.candidate, self.test_merge)
        }
        self.runs = {
            workflow_id: {
                **self.run, "id": workflow_id + 50, "workflow_id": workflow_id,
                "check_suite_id": workflow_id, "path": path, "head_sha": self.test_merge,
            }
            for workflow_id, path, _ in workflows.values()
        }
        self.checks = {self.candidate: [], self.test_merge: [
            {**self.check(binding, self.test_merge, 200 + i), "check_suite": {"id": binding.workflow_id}}
            for i, binding in enumerate(self.project_checks)
        ]}

    def effective_rules(self):
        return [
            {**row, "ruleset_id": self.number, "ruleset_source_type": "Repository",
             "ruleset_source": self.destination}
            for row in self.global_rules
        ]

    def repin(self):
        self.ruleset["rules"] = deepcopy(self.global_rules)
        self.policy = replace(self.policy, project_rules_sha256=project_rules_digest(self.effective_rules()))

    def preflight_project(self):
        return self.preflight(self.target, self.number, self.review)

    def paired_events(self):
        """A single Actions workflow produced both PR and feature push results."""
        binding = self.project_checks[0]
        suite = binding.workflow_id
        pr_run = self.runs[suite]
        pr_run.update(head_sha=self.candidate, pull_requests=[self.check_pull_request()])
        pr_check = self.checks[self.test_merge].pop(0)
        pr_check["head_sha"] = self.candidate
        self.runs[600] = dict(pr_run, id=601, check_suite_id=600, event="push", pull_requests=[])
        push_check = dict(pr_check, id=602, check_suite={"id": 600})
        self.checks[self.candidate] = [push_check, pr_check]
        self.suite.update(id=suite, app={"id": binding.app_id})
        return self.runs[600], pr_run

    def _api(self, endpoint, **kwargs):
        if endpoint != "graphql":
            self.assert_scope(endpoint)
        request = urlsplit(endpoint.removeprefix(self._repo_path))
        params = parse_qs(request.query)
        if request.path.startswith("/contents/.github/workflows/"):
            path = request.path.removeprefix("/contents/")
            return {"path": path, "type": "file", "sha": self.workflow_blobs[(path, params["ref"][0])]}
        if request.path == "/actions/runs":
            return [{"workflow_runs": [deepcopy(self.runs[int(params["check_suite_id"][0])])],
                     "total_count": 1}]
        if request.path == f"/check-suites/{self.suite['id']}":
            return deepcopy(self.suite)
        return super()._api(endpoint, **kwargs)


class ProjectProtectionsTest(unittest.TestCase):
    def test_registration_and_pinned_blob_are_verified_per_distinct_workflow(self):
        github = ProjectFixture()
        registered = {binding.workflow_id: dict(id=binding.workflow_id, state="active",
                      path=binding.workflow_path) for binding in github.project_checks}
        original = github._api
        calls = []

        def read(endpoint):
            if "/actions/workflows/" in endpoint:
                calls.append(endpoint)
                return registered[int(endpoint.rsplit("/", 1)[1])]
            return original(endpoint)

        with patch.object(github, "_api", side_effect=read):
            github.verify_project_workflows(github.base)
            self.assertEqual(len(calls), 4)
            first = github.project_checks[0]
            entry = registered[first.workflow_id]
            for change in (dict(id=1234), dict(state="disabled_manually"), dict(path="another.yml")):
                with self.subTest(change=change), patch.dict(entry, change):
                    with self.assertRaises(PublicationBlocked):
                        github.verify_project_workflows(github.base)
            github.workflow_blobs[first.workflow_path, github.base] = oid()
            with self.assertRaises(PublicationBlocked):
                github.verify_project_workflows(github.base)
        self.assertEqual(github.mutations, [])

    def test_same_name_push_and_pr_require_success_and_credit_only_the_pr(self):
        for reverse in (True, False):
            github = ProjectFixture()
            push, pr = github.paired_events()
            if reverse:
                github.checks[github.candidate].reverse()
            proof = github.preflight_project()["checks"][0]
            self.assertEqual(proof["workflow_run_id"], pr["id"])
            self.assertEqual(proof["check_id"], 200)
            self.assertEqual(proof["push"], {"check_id": 602, "workflow_run_id": push["id"],
                                             "sha": github.candidate})
            self.assertEqual(github.mutations, [])

    def test_test_merge_check_cannot_mask_failed_feature_push(self):
        github = ProjectFixture()
        push, _ = github.paired_events()
        pr_check = github.checks[github.candidate].pop()
        pr_check["head_sha"] = github.test_merge
        github.checks[github.test_merge].append(pr_check)
        proof = github.preflight_project()["checks"][0]
        self.assertEqual(proof["sha"], github.test_merge)
        self.assertEqual(proof["push"]["sha"], github.candidate)
        push["conclusion"] = "failure"
        with self.assertRaises(PublicationBlocked):
            github.preflight_project()
        self.assertEqual(github.mutations, [])

    def test_head_only_requires_corroboration_even_with_a_successful_push(self):
        github = ProjectFixture()
        _, pr = github.paired_events()
        pr["pull_requests"] = []
        with self.assertRaises(PublicationPending):
            github.preflight_project()
        github.suite["pull_requests"] = [github.check_pull_request()]
        self.assertEqual(github.preflight_project()["checks"][0]["workflow_run_id"], pr["id"])
        github.suite["pull_requests"][0]["base"]["sha"] = oid()
        with self.assertRaises(PublicationBlocked):
            github.preflight_project()
        github.checks[github.candidate].pop()
        with self.assertRaises(PublicationPending):
            github.preflight_project()

    def test_failed_ambiguous_or_untrusted_same_name_workflow_holds(self):
        for change in (
            dict(conclusion="failure"), dict(workflow_id=999), dict(head_branch="main"),
            dict(event="pull_request"), dict(event="workflow_dispatch"), dict(path="other.yml"),
            dict(head_sha=oid()), dict(id=150),
        ):
            with self.subTest(change=change):
                github = ProjectFixture()
                push, pr = github.paired_events()
                push.update(change)
                if push["event"] == "pull_request":
                    push["pull_requests"] = pr["pull_requests"]
                with self.assertRaises(PublicationBlocked):
                    github.preflight_project()
                self.assertEqual(github.mutations, [])

    def test_exact_profile_proves_all_checks_and_submits_merge_commit_only(self):
        github = ProjectFixture()
        github.global_rules.reverse()
        github.ruleset["rules"].reverse()
        evidence = github.preflight_project()
        self.assertEqual(len(evidence["checks"]), 8)
        self.assertEqual({row["context"] for row in evidence["checks"]},
                         {binding.context for binding in github.project_checks})
        self.assertTrue(all("workflow_run_id" in row for row in evidence["checks"]))
        self.assertEqual(github.mutations, [])
        github.merge_pr(github.target, github.number, github.review, before_submit=allow_submission)
        self.assertEqual(github.mutations, [
            ("PUT", f"/pulls/{github.number}/merge", {"sha": github.candidate, "merge_method": "merge"}),
        ])

    def test_legacy_has_no_fallback_and_project_requires_a_pinned_app_actor(self):
        github = ProjectFixture()
        legacy = GitHubFixture()
        legacy.global_rules = deepcopy(github.global_rules)
        legacy.ruleset["rules"] = deepcopy(legacy.global_rules)
        with self.assertRaises(PublicationBlocked):
            legacy._rules()
        for policy in (
            {"project_rules_sha256": None},
            {"project_rules_sha256": ""},
            {"actor": "a-user"},
            {"base_branch": "main"},
        ):
            with self.subTest(policy=policy), self.assertRaises(PublicationBlocked):
                replace(github.policy, **policy)
        with self.assertRaises(PublicationBlocked):
            GitHubPublisher(github.policy, gh="/bin/true", git="git", token="qualification-token")

    def test_missing_or_conflicting_role_and_provenance_bindings_refuse(self):
        github = ProjectFixture()
        first, *rest = github.project_checks
        security = github.project_checks[5]
        replacements = (
            replace(first, purpose=None),
            replace(first, purpose="security"),
            replace(first, app_id=995),
            replace(first, workflow_id=None, workflow_path=None, workflow_blob_sha=None),
            replace(first, workflow_id=security.workflow_id),
            replace(first, workflow_path=security.workflow_path),
        )
        for check in replacements:
            with self.subTest(check=check), self.assertRaises(PublicationBlocked):
                replace(github.policy, checks=(check, *rest))

    def test_rule_digest_detects_moving_and_cross_repository_protections(self):
        github = ProjectFixture()
        github.global_rules[2]["parameters"]["allowed_merge_methods"].pop()
        github.ruleset["rules"] = deepcopy(github.global_rules)
        with self.assertRaisesRegex(PublicationBlocked, "protection moved"):
            github.preflight_project()
        github.repin()
        effective = github.effective_rules()
        self.assertNotEqual(project_rules_digest(effective),
                            project_rules_digest(effective[:-1]))
        github.policy = replace(github.policy, project_rules_sha256=project_rules_digest([
            {**row, "ruleset_source": "different/repository"} for row in effective
        ]))
        with self.assertRaises(PublicationBlocked):
            github.preflight_project()
        github.repin()
        github.ruleset["source"] = "different/repository"
        with self.assertRaises(PublicationBlocked):
            github.preflight_project()

    def test_unsupported_or_weaker_rules_fail_even_if_repinned(self):
        def replace_field(kind, field, value):
            def change(rules):
                row = next(rule for rule in rules if rule["type"] == kind)
                row["parameters"][field] = value
            return change

        changes = (
            lambda rules: rules.pop(),
            lambda rules: rules.append({"type": "workflows"}),
            replace_field("required_status_checks", "strict_required_status_checks_policy", False),
            replace_field("required_status_checks", "do_not_enforce_on_create", True),
            replace_field("required_status_checks", "required_status_checks",
                          [{"context": "Source assurance", "integration_id": 15368}]),
            replace_field("pull_request", "allowed_merge_methods", ["squash"]),
            replace_field("pull_request", "allowed_merge_methods", ["merge", "unrecognized"]),
            replace_field("pull_request", "dismiss_stale_reviews_on_push", False),
            replace_field("pull_request", "required_review_thread_resolution", False),
            replace_field("pull_request", "required_approving_review_count", 1),
            replace_field("pull_request", "require_extra_approval_for_unattributed_changes", True),
            replace_field("code_scanning", "code_scanning_tools",
                          [{"tool": "CodeQL", "alerts_threshold": "none", "security_alerts_threshold": "all"}]),
        )
        for index, change in enumerate(changes):
            with self.subTest(case=index):
                github = ProjectFixture()
                change(github.global_rules)
                github.repin()
                with self.assertRaises(PublicationBlocked):
                    github.preflight_project()
                self.assertEqual(github.mutations, [])

    def test_detail_extra_rules_or_bypass_do_not_pass_even_with_pinned_effective_rules(self):
        github = ProjectFixture()
        github.ruleset["rules"].append({"type": "workflows"})
        with self.assertRaisesRegex(PublicationBlocked, "detail differs"):
            github.preflight_project()
        for update in ({"current_user_can_bypass": "always"}, {"bypass_actors": [{"actor_id": 63}]}):
            with self.subTest(update=update):
                github = ProjectFixture()
                github.ruleset.update(update)
                with self.assertRaises(PublicationBlocked):
                    github.preflight_project()

    def test_stale_code_scanning_producer_or_server_gate_refuses(self):
        github = ProjectFixture()
        security = github.project_checks[5]
        github.workflow_blobs[(security.workflow_path, github.test_merge)] = oid()
        with self.assertRaises(PublicationBlocked):
            github.preflight_project()
        github.workflow_blobs[(security.workflow_path, github.test_merge)] = security.workflow_blob_sha
        github.runs[security.workflow_id]["head_sha"] = oid()
        with self.assertRaises(PublicationBlocked):
            github.preflight_project()
        github.runs[security.workflow_id]["head_sha"] = github.test_merge
        github.runs[security.workflow_id]["head_repository"] = {
            **github.repository, "full_name": "different/repository",
        }
        with self.assertRaises(PublicationBlocked):
            github.preflight_project()
        github.runs[security.workflow_id]["head_repository"] = github.repository
        checks = github.checks[github.test_merge]
        github.checks[github.test_merge] = [
            row for row in checks if row["name"] != security.context
        ]
        with self.assertRaises(PublicationPending):
            github.preflight_project()
        github.checks[github.test_merge] = checks
        github.pr["mergeable_state"] = "blocked"
        with self.assertRaises(PublicationPending):
            github.preflight_project()

    def test_moving_rules_after_owner_guard_never_launch_merge(self):
        github = ProjectFixture()

        def move_protection():
            github.global_rules[-1]["parameters"]["code_scanning_tools"][0]["alerts_threshold"] = "none"

        with self.assertRaises(PublicationBlocked):
            github.merge_pr(github.target, github.number, github.review, before_submit=move_protection)
        self.assertEqual(github.mutations, [])
