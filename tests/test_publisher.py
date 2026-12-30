"""Offline publication qualification with an isolated GitHub and Git boundary."""

from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from uif.publisher import (
    GitHubPublisher,
    Publication,
    PublicationBlocked,
    PublicationNotSubmitted,
    PublicationPending,
    PublicationUnavailable,
    PublicationUncertain,
    PublisherPolicy,
    ReviewEvidence,
    RulesetWitness,
    TrustedCheck,
)


def oid():
    return uuid4().hex + uuid4().hex[:8]


def allow_submission():
    pass


class GitHubFixture(GitHubPublisher):
    def __init__(self):
        self.destination = f"owner-{uuid4().hex}/project-{uuid4().hex}"
        self.actor = f"publisher-{uuid4().hex}"
        self.base = oid()
        self.candidate = oid()
        self.tree = oid()
        self.test_merge = oid()
        self.merge = oid()
        self.ref = f"feature/delivery-{uuid4()}"
        self.target = Publication(self.destination, self.ref, "develop", self.base, self.candidate, self.tree,
                                  self.ref.removeprefix("feature/delivery-"))
        self.review = ReviewEvidence(self.candidate, self.base, self.actor, ())
        self.security = TrustedCheck("Static security check", 321)
        self.engineering = TrustedCheck("Engineering check", 654, 28, ".github/workflows/check.yml", oid())
        policy = PublisherPolicy(self.destination, 42, "develop", self.actor,
                                 (self.security, self.engineering))
        super().__init__(policy, gh="/bin/true", git="git", token="qualification-token")
        self.repository = {"full_name": self.destination, "id": policy.repository_id}
        self.metadata = {**self.repository, "private": False, "visibility": "public",
                         "allow_merge_commit": True, "archived": False, "disabled": False,
                         "permissions": {"push": True}}
        self.number = 42
        self.url = f"https://github.com/{self.destination}/pull/{self.number}"
        self.present = True
        self.duplicates = False
        self.pr = {
            "number": self.number, "html_url": self.url, "state": "open", "draft": False, "merged": False,
            "base": {"ref": "develop", "repo": self.repository, "sha": self.base},
            "head": {"ref": self.ref, "repo": self.repository, "sha": self.candidate},
            "user": {"login": self.actor}, "body": self._marker(self.target),
            "mergeable": True, "mergeable_state": "clean", "merge_commit_sha": self.test_merge,
        }
        self.tip = self.base
        self.feature = [{"ref": f"refs/heads/{self.ref}", "object": {"type": "commit", "sha": self.candidate}}]
        self.global_rules = [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {"type": "pull_request", "parameters": {
                "required_approving_review_count": 0, "require_code_owner_review": False,
                "require_last_push_approval": False, "required_review_thread_resolution": True,
                "allowed_merge_methods": ["merge"],
            }},
            {"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": True, "do_not_enforce_on_create": False,
                "required_status_checks": [{"context": binding.context, "integration_id": binding.app_id}
                                            for binding in policy.checks],
            }},
        ]
        self.ruleset = {"id": self.number, "source": self.destination, "source_type": "Repository",
                        "target": "branch", "enforcement": "active", "bypass_actors": [],
                        "current_user_can_bypass": "never", "rules": deepcopy(self.global_rules)}
        self.checks = {
            self.candidate: [self.check(self.security, self.candidate, 73)],
            self.test_merge: [self.check(self.engineering, self.test_merge, 74)],
        }
        self.statuses = []
        self.run = {"id": 45, "workflow_id": self.engineering.workflow_id, "check_suite_id": 50,
                    "event": "pull_request", "head_branch": self.ref, "head_sha": self.candidate,
                    "path": f"{self.engineering.workflow_path}@refs/pull/{self.number}/merge",
                    "repository": self.repository, "head_repository": self.repository,
                    "status": "completed", "conclusion": "success", "pull_requests": []}
        self.suite = {"id": 50, "app": {"id": self.engineering.app_id}, "head_branch": self.ref,
                      "head_sha": self.candidate, "repository": self.repository, "pull_requests": []}
        self.blobs = {sha: self.engineering.workflow_blob_sha for sha in (self.candidate, self.base)}
        self.thread_pages = [([], False, None)]
        self.reviews = []
        self.review_decision = None
        self.viewer = self.actor
        self.calls = []
        self.mutations = []
        self.commits = {
            self.candidate: self.commit(self.candidate, [self.base]),
            self.test_merge: self.commit(self.test_merge, [self.base, self.candidate]),
            self.merge: self.commit(self.merge, [self.base, self.candidate]),
        }
        self.lost_response = False
        self.destination_contains_merge = True

    def commit(self, sha, parents):
        return {"sha": sha, "parents": [{"sha": parent} for parent in parents], "tree": {"sha": self.tree}}

    def check_pull_request(self):
        repo = {"id": self.repository["id"], "name": self.destination.split("/", 1)[1],
                "url": f"https://api.github.com/repos/{self.destination}"}
        return {"number": self.number, "id": 183, "url": f"https://api.github.com/repos/{self.destination}/pulls/{self.number}",
                "head": {"ref": self.ref, "sha": self.candidate, "repo": repo},
                "base": {"ref": "develop", "sha": self.base, "repo": repo}}

    @staticmethod
    def check(binding, sha, check_id):
        return {"name": binding.context, "app": {"id": binding.app_id}, "id": check_id,
                "head_sha": sha, "status": "completed", "conclusion": "success", "check_suite": {"id": 50}}

    def _api(self, endpoint, *, method="GET", payload=None, paginate=False, before_submit=None):
        if before_submit is not None:
            before_submit()
        self.calls.append((method, endpoint, payload))
        if endpoint == "user":
            return {"login": self.viewer}
        if endpoint == "graphql":
            cursor = payload["variables"]["cursor"]
            index = 0 if cursor is None else int(cursor)
            nodes, more, next_cursor = self.thread_pages[index]
            authenticate_user = payload["variables"]["userAuth"]
            viewer = {"viewer": {"login": self.viewer}} if authenticate_user else {}
            permission = {"viewerPermission": "WRITE"} if authenticate_user else {}
            return {"data": {**viewer, "repository": {
                "nameWithOwner": self.destination, **permission, "pullRequest": {
                    "number": self.number, "url": self.url, "state": "OPEN", "isDraft": False,
                    "headRefName": self.pr["head"]["ref"], "headRefOid": self.pr["head"]["sha"],
                    "baseRefName": self.pr["base"]["ref"], "baseRefOid": self.pr["base"]["sha"],
                    "reviewDecision": self.review_decision,
                    "reviewThreads": {"nodes": nodes, "pageInfo": {"hasNextPage": more, "endCursor": next_cursor}},
                },
            }}}
        self.assert_scope(endpoint)
        request = urlsplit(endpoint.removeprefix(self._repo_path))
        path = request.path
        params = parse_qs(request.query)
        if path == "":
            return deepcopy(self.metadata)
        if path == "/branches/develop":
            return {"name": "develop", "protected": True, "commit": {"sha": self.tip}}
        if path == f"/git/matching-refs/heads/{self.ref}":
            return [deepcopy(self.feature)]
        if path.startswith("/git/commits/"):
            return deepcopy(self.commits[path.rsplit("/", 1)[1]])
        if path == "/pulls" and method == "GET":
            expected_owner = self.destination.partition("/")[0]
            assert params["state"] == ["all"] and params["head"] == [f"{expected_owner}:{self.ref}"]
            if self.duplicates:
                return [[{"number": self.number}], [{"number": self.number + 1}]]
            return [[{"number": self.number}] if self.present else []]
        if path == f"/pulls/{self.number}":
            if method == "PATCH":
                self.mutations.append((method, path, payload))
                self.pr["base"]["sha"] = self.tip
            return deepcopy(self.pr)
        if path == "/pulls" and method == "POST":
            self.mutations.append((method, path, payload))
            self.pr["body"] = payload["body"]
            self.present = True
            if self.lost_response:
                raise PublicationUncertain("Original PR response lost")
            return deepcopy(self.pr)
        if path == f"/pulls/{self.number}/merge" and method == "PUT":
            self.mutations.append((method, path, payload))
            self.record_merge()
            if self.lost_response:
                raise PublicationUncertain("Original merge response lost")
            return {"merged": True}
        if path == f"/pulls/{self.number}/reviews":
            return [deepcopy(self.reviews)]
        if path == "/rules/branches/develop":
            return [[{**row, "ruleset_id": self.number, "ruleset_source_type": "Repository",
                      "ruleset_source": self.destination} for row in deepcopy(self.global_rules)]]
        if path == f"/rulesets/{self.number}":
            return deepcopy(self.ruleset)
        if path.endswith("/statuses"):
            return [deepcopy(self.statuses)]
        if path.endswith("/check-runs"):
            sha = path.split("/")[2]
            rows = deepcopy(self.checks[sha])
            return [{"check_runs": rows, "total_count": len(rows)}]
        if path == f"/contents/{self.engineering.workflow_path}":
            return {"path": self.engineering.workflow_path, "type": "file", "sha": self.blobs[params["ref"][0]]}
        if path == "/actions/runs":
            assert params["check_suite_id"] == ["50"]
            return [{"workflow_runs": [deepcopy(self.run)], "total_count": 1}]
        if path == "/check-suites/50":
            return deepcopy(self.suite)
        if path == f"/compare/{self.merge}...{self.tip}":
            return {"status": "ahead", "behind_by": 0, "base_commit": {"sha": self.merge},
                    "merge_base_commit": {"sha": self.merge if self.destination_contains_merge else self.base}}
        raise AssertionError(f"Unexpected fixture request {method} {endpoint}")

    def assert_scope(self, endpoint):
        assert endpoint == self._repo_path or endpoint.startswith(self._repo_path + "/"), endpoint

    def record_merge(self):
        self.pr.update({"merged": True, "state": "closed", "merged_by": {"login": self.actor},
                        "merged_at": "2026-01-01T00:00:00Z", "merge_commit_sha": self.merge})
        self.tip = self.merge


class PublisherTest(unittest.TestCase):
    def setUp(self):
        self.github = GitHubFixture()

    def assertRefused(self, expected=PublicationBlocked):
        github = self.github
        with self.assertRaises(expected):
            github.merge_pr(github.target, github.number, github.review, before_submit=allow_submission)
        self.assertEqual(github.mutations, [])

    def test_protected_preflight_and_original_merge_recovery(self):
        github = self.github
        self.assertEqual(github.lookup_branch(github.target), github.candidate)
        self.assertEqual(github.lookup_pr(github.target).number, github.number)
        self.assertIsNone(github.lookup_merge(github.target, github.number))
        evidence = github.preflight(github.target, github.number, github.review)
        self.assertEqual([row["sha"] for row in evidence["checks"]], [github.candidate, github.test_merge])
        self.assertEqual(evidence["checks"][1]["workflow_run_id"], github.run["id"])
        github.lost_response = True
        with self.assertRaises(PublicationUncertain):
            github.merge_pr(github.target, github.number, github.review, before_submit=allow_submission)
        self.assertEqual(github.mutations, [(
            "PUT", f"/pulls/{github.number}/merge", {"sha": github.candidate, "merge_method": "merge"},
        )])
        github.feature = []  # Merge readback is independent of the feature branch's lifetime.
        github.tip = oid()
        receipt = github.lookup_merge(github.target, github.number)
        self.assertEqual((receipt.number, receipt.url, receipt.merge_sha, receipt.tree, receipt.base_tip),
                         (github.number, github.url, github.merge, github.tree, github.tip))
        self.assertEqual(len(github.mutations), 1)

    def test_create_recovery_finds_only_original_marker(self):
        github = self.github
        github.present = False
        self.assertIsNone(github.lookup_pr(github.target))
        github.lost_response = True
        with self.assertRaises(PublicationUncertain):
            github.create_pr(github.target, "Delivery", "Reviewed qualification changes.",
                             before_submit=allow_submission)
        record = github.lookup_pr(github.target)
        self.assertEqual(record.url, github.url)
        self.assertEqual(github.mutations[0][2]["base"], "develop")
        with self.assertRaises(PublicationBlocked):
            github.create_pr(github.target, "Delivery", "Attempted duplicate", before_submit=allow_submission)
        github.pr["body"] = "An unrelated operation"
        with self.assertRaises(PublicationBlocked):
            github.lookup_pr(github.target)
        self.assertEqual(len(github.mutations), 1)

    def test_merge_guard_runs_once_after_preflight_and_proves_non_submission_on_denial(self):
        github = self.github
        fault = OSError("Final tracker read was unavailable")
        checks_at_guard = []

        def deny():
            checks_at_guard.append(github.calls[-1])
            raise fault

        with self.assertRaises(OSError) as denied:
            github.merge_pr(github.target, github.number, github.review, before_submit=deny)
        self.assertIs(denied.exception, fault)
        self.assertEqual(checks_at_guard, [("GET", f"{github._repo_path}/pulls/{github.number}", None)])
        self.assertEqual(github.mutations, [])
        github.tip = oid()
        with self.assertRaises(PublicationBlocked):
            github.merge_pr(github.target, github.number, github.review, before_submit=deny)
        self.assertEqual(len(checks_at_guard), 1)

    def test_local_transport_guard_can_stop_after_final_github_read(self):
        github = self.github
        steps = []
        def initial():
            steps.append(len(github.calls))
        def stop():
            self.assertGreater(len(github.calls), steps[0])
            self.assertEqual(github.calls[-1][1], f"{github._repo_path}/pulls/{github.number}")
            raise PublicationBlocked("revoked")
        with self.assertRaisesRegex(PublicationBlocked, "revoked"):
            github.merge_pr(github.target, github.number, github.review, before_submit=initial,
                            before_transport=stop)
        self.assertFalse(github.mutations)

    def test_repository_read_refuses_unknown_conflicting_and_nonpublic_source(self):
        for private, visibility in ((True, "public"), (False, "internal"),
                                    (True, "private"), (None, "public"), (False, None)):
            github = GitHubFixture()
            github.metadata.update(private=private, visibility=visibility)
            with self.subTest(private=private, visibility=visibility), self.assertRaises(PublicationBlocked):
                github.base_tip(github.destination, "develop")

    def test_retarget_during_linear_guard_is_blocked_before_merge_put(self):
        github = self.github
        marked = []

        def retarget():
            github.pr["base"]["ref"] = "other-protected-branch"

        with self.assertRaisesRegex(PublicationBlocked, "base repository/branch changed"):
            github.merge_pr(github.target, github.number, github.review, before_submit=retarget,
                            before_transport=lambda: marked.append(True))
        self.assertFalse(marked)
        self.assertEqual(github.mutations, [])

    def test_merge_evidence_callback_precedes_tracker_guard_and_cannot_replace_test_merge_pin(self):
        github = self.github
        observed = []

        def verified(evidence):
            observed.append("checks")
            self.assertEqual([row["check_id"] for row in evidence["checks"]], [73, 74])
            evidence["test_merge_sha"] = oid()

        def tracker():
            self.assertEqual(observed, ["checks"])
            observed.append("tracker")
            github.calls.append(("tracker", "verified", None))

        def mark():
            self.assertEqual(github.calls[-3:], [
                ("tracker", "verified", None),
                ("GET", f"{github._repo_path}/branches/develop", None),
                ("GET", f"{github._repo_path}/pulls/{github.number}", None),
            ])
            self.assertFalse(github.mutations)
            observed.append("marker")

        github.merge_pr(github.target, github.number, github.review, before_submit=tracker,
                        on_verified=verified, before_transport=mark)
        self.assertEqual(observed, ["checks", "tracker", "marker"])
        self.assertEqual(github.mutations, [
            ("PUT", f"/pulls/{github.number}/merge", {"sha": github.candidate, "merge_method": "merge"}),
        ])

    def test_pull_request_guard_observes_preflight_before_submission(self):
        github = self.github
        github.present = False

        def deny():
            self.assertIn("/pulls?", github.calls[-1][1])
            raise PublicationBlocked("Tracker authority changed")

        with self.assertRaisesRegex(PublicationBlocked, "Tracker authority changed"):
            github.create_pr(github.target, "Delivery", "Proposed changes.", before_submit=deny)
        self.assertFalse(github.present)
        self.assertEqual(github.mutations, [])

    def test_revision_keeps_original_pr_and_checks_findings_on_live_base(self):
        github = self.github
        fresh = oid()
        github.tip = fresh
        revised = replace(github.target, base_sha=fresh, candidate_sha=oid(), candidate_tree=oid(),
                          previous_sha=github.candidate)
        self.assertEqual(revised.parents(), [fresh, github.candidate])
        self.assertEqual(github.revision_branch(revised), github.candidate)
        github.check_revision(github.target, github.number)
        self.assertEqual(github.lookup_pr(github.target).number, github.number)
        with self.assertRaisesRegex(PublicationBlocked, "already has a pull request"):
            github.check_revision(github.target, None)
        github.thread_pages = [([{"isResolved": False}], False, None)]
        with self.assertRaisesRegex(PublicationBlocked, "unresolved review threads"):
            github.check_revision(github.target, github.number)
        github.thread_pages = [([], False, None)]
        github.reviews = [{"user": {"login": "reviewer"}, "state": "CHANGES_REQUESTED"}]
        with self.assertRaisesRegex(PublicationBlocked, "outstanding requested changes"):
            github.check_revision(github.target, github.number)
        github.reviews = []
        github.pr["user"]["login"] = "another-publisher"
        with self.assertRaisesRegex(PublicationBlocked, "original publication intent and owner"):
            github.check_revision(github.target, github.number)
        github.present = False
        github.check_revision(github.target, None)
        self.assertEqual(github.mutations, [])

    def test_revision_readback_never_adopts_a_missing_or_unrelated_ref(self):
        github = self.github
        revised = replace(github.target, base_sha=oid(), candidate_sha=oid(), previous_sha=github.candidate)
        self.assertEqual(github.revision_branch(revised), github.candidate)
        github.feature[0]["object"]["sha"] = revised.candidate_sha
        self.assertEqual(github.revision_branch(revised), revised.candidate_sha)
        github.feature[0]["object"]["sha"] = oid()
        with self.assertRaisesRegex(PublicationBlocked, "unrelated candidate"):
            github.revision_branch(revised)
        github.feature = []
        with self.assertRaisesRegex(PublicationBlocked, "absent"):
            github.revision_branch(revised)

    def test_revised_merge_checks_exact_new_base_old_parent_and_original_pull_request(self):
        github = self.github
        old = github.candidate
        github.base = github.tip = oid()
        github.candidate = oid()
        github.feature[0]["object"]["sha"] = github.candidate
        github.pr["head"]["sha"] = github.candidate
        github.pr["base"]["sha"] = github.base
        progress = replace(github.target, base_sha=github.base, candidate_sha=github.candidate, previous_sha=old)
        review = replace(github.review, base_sha=github.base, candidate_sha=github.candidate)
        github.commits[github.candidate] = github.commit(github.candidate, [github.base, old])
        github.commits[github.test_merge] = github.commit(github.test_merge, [github.base, github.candidate])
        github.commits[github.merge] = github.commit(github.merge, [github.base, github.candidate])
        github.run["head_sha"] = github.candidate
        github.checks[github.candidate] = [github.check(github.security, github.candidate, 99)]
        github.blobs[github.base] = github.blobs[github.candidate] = github.engineering.workflow_blob_sha
        github.merge_pr(progress, github.number, review, before_submit=allow_submission)
        self.assertEqual(github.lookup_merge(progress, github.number).merge_sha, github.merge)
        self.assertEqual(github.mutations[0][2]["sha"], github.candidate)

    def test_same_branch_refresh_preserves_all_merge_guards(self):
        github = self.github
        prior = github.target
        github.base = github.tip = oid()
        github.candidate = oid()
        github.feature[0]["object"]["sha"] = github.pr["head"]["sha"] = github.candidate
        revised = replace(prior, base_sha=github.base, candidate_sha=github.candidate,
                          previous_sha=prior.candidate_sha)
        github.commits[github.candidate] = github.commit(github.candidate, revised.parents())
        github.commits[github.test_merge] = github.commit(github.test_merge, [github.base, github.candidate])

        def refresh(check=allow_submission, history=None):
            github.refresh_base(revised, github.number, history or [prior], before_submit=check,
                                before_transport=allow_submission)

        with self.assertRaises(PublicationBlocked):
            refresh(lambda: github.pr["base"].update(ref="other"))
        github.pr["base"]["ref"] = "develop"
        with self.assertRaises(PublicationBlocked):
            refresh(lambda: setattr(github, "tip", oid()))
        github.tip = github.base
        with patch.object(github, "_base_tip", return_value=oid()), self.assertRaises(PublicationBlocked):
            refresh()
        with patch.dict(github.pr["base"], ref="other"), self.assertRaises(PublicationBlocked):
            refresh()
        with patch.dict(github.pr["base"], sha=oid()), self.assertRaises(PublicationBlocked):
            refresh()
        with patch.dict(github.pr["head"], sha=oid()), self.assertRaises(PublicationBlocked):
            refresh()
        self.assertFalse(github.mutations)
        # Two pushes can precede the first refresh. The snapshot is still A.
        middle = replace(prior, candidate_sha=oid(), base_sha=oid(), previous_sha=prior.candidate_sha)
        revised = replace(revised, previous_sha=middle.candidate_sha)
        github.commits[github.candidate] = github.commit(github.candidate, revised.parents())
        with self.assertRaises(PublicationBlocked):
            refresh(history=[prior, replace(middle, previous_sha=oid())])
        refresh(history=[prior, middle])
        self.assertEqual(github.pr_base(revised, github.number), github.base)
        with self.assertRaises(PublicationBlocked):
            refresh()
        self.assertEqual(github.mutations, [("PATCH", f"/pulls/{github.number}", {"base": "develop"})])

    def test_base_and_feature_sha_drift_block_merge(self):
        self.github.tip = oid()
        self.assertRefused()
        self.github.tip = self.github.base
        self.github.feature[0]["object"]["sha"] = oid()
        self.assertRefused()

    def test_check_revalidation_catches_changed_base_at_last_read(self):
        github = self.github
        with patch.object(github, "_base_tip", side_effect=[github.base, oid()]):
            self.assertRefused()

    def test_candidate_test_merge_must_have_exact_parents_and_tree(self):
        for part in ("candidate", "test_merge"):
            with self.subTest(part=part):
                self.github = GitHubFixture()
                self.github.commits[getattr(self.github, part)]["tree"]["sha"] = oid()
                self.assertRefused()
        github = self.github = GitHubFixture()
        github.commits[github.test_merge]["parents"].reverse()
        self.assertRefused()

    def test_operation_branch_namespace_and_duplicate_pr(self):
        github = self.github
        with self.assertRaises(PublicationBlocked):
            replace(github.target, branch=f"feature/unrelated-{uuid4()}")
        github.feature.append({"ref": f"refs/heads/{github.ref}-similar", "object": {}})
        with self.assertRaises(PublicationBlocked):
            github.lookup_branch(github.target)
        github.feature.pop()
        github.duplicates = True
        with self.assertRaises(PublicationBlocked):
            github.lookup_pr(github.target)

    def test_readback_rejects_fork_other_pr_or_other_publisher(self):
        github = self.github
        github.pr["head"]["repo"] = {**github.repository, "id": 81}
        self.assertRefused()
        github.pr["head"]["repo"] = github.repository
        github.pr["user"]["login"] = "another-publisher"
        self.assertRefused()
        github.pr["user"]["login"] = github.actor
        github.viewer = "another-publisher"
        self.assertRefused()
        github.viewer = github.actor
        github.metadata["permissions"]["push"] = False
        self.assertRefused()

    def test_rules_must_bind_source_strict_checks_merge_method_and_conversations(self):
        changes = (
            ("strict_required_status_checks_policy", False, 3),
            ("required_status_checks", [{"context": "Static security check", "integration_id": 321}], 3),
            ("allowed_merge_methods", ["squash"], 2),
            ("required_review_thread_resolution", False, 2),
            ("required_approving_review_count", 1, 2),
        )
        for field, value, index in changes:
            with self.subTest(field=field):
                github = self.github = GitHubFixture()
                github.global_rules[index]["parameters"][field] = value
                github.ruleset["rules"] = deepcopy(github.global_rules)
                self.assertRefused()
        for field, value in (("current_user_can_bypass", "always"), ("bypass_actors", [{"actor_id": 10}]),
                             ("source", "other/repository")):
            with self.subTest(field=field):
                github = self.github = GitHubFixture()
                github.ruleset[field] = value
                self.assertRefused()

    def test_app_route_requires_exact_witness_when_github_omits_bypass_actors(self):
        github = self.github
        github._app_auth = True
        github.actor = github.actor + "[bot]"
        github.pr["user"] = {"login": github.actor, "type": "Bot"}
        github.policy = replace(github.policy, actor=github.actor)
        del github.metadata["permissions"]
        del github.ruleset["bypass_actors"]
        github.ruleset["updated_at"] = "2026-01-01T00:00:00.123Z"
        self.assertRefused()
        witness = RulesetWitness(ruleset_id=github.number, updated_at=github.ruleset["updated_at"], bypass_actors=[])
        github.policy = replace(github.policy, ruleset_witnesses=(witness,))
        proof = github.preflight(github.target, github.number, github.review)
        self.assertEqual(proof["ruleset_ids"], [github.number])
        self.assertTrue(all(endpoint != "user" for _, endpoint, _ in github.calls))
        self.assertTrue(all(not body["variables"]["userAuth"] for _, path, body in github.calls if path == "graphql"))

        github.ruleset["current_user_can_bypass"] = "always"
        self.assertRefused()
        github.ruleset["current_user_can_bypass"] = "never"
        github.ruleset["bypass_actors"] = [{"actor_id": 42}]
        self.assertRefused()
        github.ruleset["bypass_actors"] = []
        github.ruleset["updated_at"] = "2026-01-01T00:00:00.124Z"
        self.assertRefused()

    def test_ruleset_witness_requires_explicit_empty_list_and_cannot_replace_user_permission(self):
        github = self.github
        updated = "2026-01-01T00:00:00Z"
        with self.assertRaises(PublicationBlocked):
            RulesetWitness(ruleset_id=github.number, updated_at=updated, bypass_actors=None)
        github.policy = replace(github.policy, ruleset_witnesses=(RulesetWitness(github.number, updated, []),))
        github.ruleset["updated_at"] = updated
        del github.ruleset["bypass_actors"]
        self.assertRefused()

    def test_missing_in_progress_or_contested_check_blocks_submission(self):
        github = self.github
        good = deepcopy(github.checks[github.candidate][0])
        for variant, error in (([], PublicationPending), ([{**good, "status": "queued"}], PublicationPending),
                               ([{**good, "conclusion": "neutral"}], PublicationBlocked),
                               ([{**good, "app": {"id": 1}}], PublicationBlocked),
                               ([good, {**good, "id": 63}], PublicationBlocked),
                               ([{**good, "head_sha": oid()}], PublicationBlocked)):
            with self.subTest(variant=variant):
                github.checks[github.candidate] = variant
                self.assertRefused(error)
        github.checks[github.candidate] = [good]
        github.statuses = [{"context": github.security.context}]
        self.assertRefused()

    def test_merge_commit_check_failure_cannot_fall_back_to_successful_head(self):
        github = self.github
        github.checks[github.test_merge].append({
            **github.check(github.security, github.test_merge, 90), "conclusion": "failure",
        })
        self.assertRefused()

    def test_provenance_checks_workflow_id_path_content_and_run_source(self):
        for key, value in (("workflow_id", 999), ("head_sha", oid()), ("event", "push"),
                           ("head_branch", "unreviewed"), ("path", ".github/workflows/other.yml"),
                           ("head_repository", {"id": 99, "full_name": "different/fork"}),
                           ("conclusion", "cancelled")):
            with self.subTest(key=key):
                self.github = GitHubFixture()
                self.github.run[key] = value
                self.assertRefused()
        self.github = GitHubFixture()
        self.github.blobs[self.github.candidate] = oid()
        self.assertRefused()

    def test_workflow_ref_and_explicit_associations_cannot_claim_another_pull_request(self):
        github = self.github
        github.run["path"] = f"{github.engineering.workflow_path}@refs/pull/99/merge"
        self.assertRefused()
        github.run["path"] = github.engineering.workflow_path
        association = github.check_pull_request()
        variants = ({**association, "number": 99},
                    {**association, "base": {**association["base"], "ref": "main"}},
                    {**association, "base": {**association["base"], "sha": oid()}},
                    {**association, "head": {**association["head"], "sha": oid()}},
                    {**association, "head": {**association["head"], "ref": "feature/other"}},
                    {**association, "base": {**association["base"], "repo": {"id": 999}}})
        for variant in variants:
            with self.subTest(variant=variant):
                github.run["pull_requests"] = [variant]
                self.assertRefused()
        github.run["pull_requests"] = [association]
        github.checks[github.test_merge][0]["pull_requests"] = [variants[0]]
        self.assertRefused()

    def test_conflicting_security_check_cannot_borrow_engineering_provenance(self):
        github = self.github
        association = github.check_pull_request()
        github.run["pull_requests"] = [association]
        check = github.checks[github.candidate][0]
        check["pull_requests"] = [{**association, "number": 99}]
        self.assertRefused()
        check["pull_requests"] = [association]
        self.assertEqual(github.preflight(github.target, github.number, github.review)["number"],
                         github.number)

    def test_bare_workflow_metadata_without_pr_association_is_corroborated_by_test_merge(self):
        github = self.github
        github.run["path"] = github.engineering.workflow_path
        github.checks[github.test_merge][0]["pull_requests"] = []
        evidence = github.preflight(github.target, github.number, github.review)
        self.assertEqual(evidence["checks"][1]["sha"], github.test_merge)
        self.assertEqual(evidence["checks"][1]["workflow_run_id"], github.run["id"])

    def test_candidate_only_check_needs_exact_pull_request_association(self):
        github = self.github
        github.run["path"] = github.engineering.workflow_path
        github.checks[github.test_merge] = []
        check = github.check(github.engineering, github.candidate, 74)
        github.checks[github.candidate].append(check)
        self.assertRefused(PublicationPending)
        association = github.check_pull_request()
        github.suite["pull_requests"] = [association]
        proof = github.preflight(github.target, github.number, github.review)
        self.assertEqual(proof["checks"][1]["workflow_run_id"], github.run["id"])
        self.assertEqual(proof["checks"][1]["sha"], github.candidate)
        github.suite["pull_requests"] = [{**association, "base": {**association["base"], "ref": "wrong-base"}}]
        self.assertRefused()
        check["pull_requests"] = [association]
        github.suite["pull_requests"] = []
        proof = github.preflight(github.target, github.number, github.review)
        self.assertEqual(proof["checks"][1]["sha"], github.candidate)
        github.run["pull_requests"] = [{**association, "number": 99}]
        self.assertRefused()

    def test_latest_review_and_every_conversation_page_are_checked(self):
        github = self.github
        github.thread_pages = [([{"isResolved": True}], True, "1"), ([{"isResolved": False}], False, None)]
        self.assertRefused()
        github.thread_pages = [([], False, None)]
        github.reviews = [{"user": {"login": "reviewer"}, "state": "CHANGES_REQUESTED"},
                          {"user": {"login": "reviewer"}, "state": "COMMENTED"}]
        self.assertRefused()
        github.reviews.append({"user": {"login": "reviewer"}, "state": "APPROVED"})
        self.assertEqual(github.preflight(github.target, github.number, github.review)["number"], github.number)
        github.review = replace(github.review, open_findings=("Review defect",))
        self.assertRefused()

    def test_destination_readback_requires_real_ancestry_and_actual_merge_tree(self):
        github = self.github
        github.record_merge()
        github.tip = oid()
        github.destination_contains_merge = False
        with self.assertRaises(PublicationBlocked):
            github.lookup_merge(github.target, github.number)
        github.tip = github.merge
        github.commits[github.merge]["parents"].reverse()
        with self.assertRaises(PublicationBlocked):
            github.lookup_merge(github.target, github.number)
        github.commits[github.merge] = github.commit(github.merge, [github.base, github.candidate])
        github.pr["merged_by"]["login"] = "another-publisher"
        with self.assertRaises(PublicationBlocked):
            github.lookup_merge(github.target, github.number)

    def test_push_uses_clean_local_object_store_exact_ref_creation_lease_and_isolated_token(self):
        github = self.github
        github.feature = []
        real_run = github._run
        git_env = github._environment(authenticated=False)
        with TemporaryDirectory() as temporary:
            repo = Path(temporary)

            def git(*args):
                return subprocess.run([github._git, "-C", str(repo), *args], check=True,
                                      env=git_env, capture_output=True, text=True).stdout.strip()

            git("init", "--quiet")
            workflow = repo / github.engineering.workflow_path
            workflow.parent.mkdir(parents=True)
            workflow.write_text("name: trusted", encoding="utf-8")
            git("add", github.engineering.workflow_path)
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "base")
            binding = replace(github.engineering, workflow_blob_sha=git("hash-object", str(workflow)))
            github.policy = replace(github.policy, checks=(github.security, binding))
            (repo / "change.txt").write_text("synthetic candidate", encoding="utf-8")
            git("add", "change.txt")
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "candidate")
            github.tip = github.base = git("rev-parse", "HEAD^1")
            github.candidate = git("rev-parse", "HEAD")
            github.tree = git("rev-parse", "HEAD^{tree}")
            target = replace(github.target, base_sha=github.base, candidate_sha=github.candidate, candidate_tree=github.tree)
            pushed = []

            def run(command, **options):
                if not options.get("remote_mutation"):
                    self.assertNotIn("GH_TOKEN", github._environment(authenticated=False))
                    return real_run(command, **options)
                options["before_submit"]()
                self.assertNotEqual(Path(command[2]), repo)
                self.assertTrue(options.get("authenticated"))
                self.assertEqual(github._environment(authenticated=True)["GH_TOKEN"], "qualification-token")
                self.assertIn(f"--force-with-lease=refs/heads/{github.ref}:", command)
                self.assertIn("http.followRedirects=false", command)
                self.assertIn(f"https://github.com/{github.destination}.git", command)
                self.assertNotIn("qualification-token", " ".join(command))
                self.assertEqual(command[-1], f"{github.candidate}:refs/heads/{github.ref}")
                staged_tree = github._git_local(Path(command[2]), "rev-parse", f"{github.candidate}^{{tree}}")
                self.assertEqual(staged_tree.strip(), github.tree)
                pushed.append(command)
                github.feature = [{"ref": f"refs/heads/{github.ref}", "object": {
                    "sha": github.candidate, "type": "commit",
                }}]
                raise PublicationUncertain("GitHub accepted the branch, response lost")

            with patch.object(github, "_run", side_effect=run):
                with self.assertRaises(PublicationUncertain):
                    github.push_branch(target, repo, before_submit=allow_submission)
                self.assertEqual(github.lookup_branch(target), github.candidate)
                with self.assertRaises(PublicationBlocked):
                    github.push_branch(target, repo, before_submit=allow_submission)
                self.assertEqual(len(pushed), 1)
                github.feature = []
                github.policy = replace(github.policy, checks=(github.security, github.engineering))
                with self.assertRaisesRegex(PublicationBlocked, "reviewed engineering workflow"):
                    github.push_branch(target, repo, before_submit=allow_submission)
                github.policy = replace(github.policy, checks=(github.security, binding))
                (workflow.parent / "unreviewed.yml").write_text("name: unreviewed", encoding="utf-8")
                git("add", str(workflow.parent))
                git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--amend", "--no-edit", "-q")
                changed = replace(target, candidate_sha=git("rev-parse", "HEAD"),
                                  candidate_tree=git("rev-parse", "HEAD^{tree}"))
                with self.assertRaisesRegex(PublicationBlocked, "workflow"):
                    github.push_branch(changed, repo, before_submit=allow_submission)
                self.assertEqual(len(pushed), 1)

            # Refresh on new base while retaining the published candidate as a parent.
            git("switch", "--detach", target.base_sha)
            (repo / "upstream.txt").write_text("new integration base", encoding="utf-8")
            git("add", "upstream.txt")
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "new base")
            fresh = git("rev-parse", "HEAD")
            (repo / "change.txt").write_text("qualified against current base", encoding="utf-8")
            git("add", "change.txt")
            tree = git("write-tree")
            refreshed = git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit-tree", tree,
                            "-p", fresh, "-p", target.candidate_sha, "-m", "refresh original candidate")
            revision = replace(target, base_sha=fresh, candidate_sha=refreshed, candidate_tree=tree,
                               previous_sha=target.candidate_sha)
            github.tip = fresh
            github.feature = [{"ref": f"refs/heads/{github.ref}", "object": {
                "type": "commit", "sha": target.candidate_sha,
            }}]
            observed = []

            def deny_refresh():
                raise PublicationBlocked("Tracker authority changed before push")

            def refresh(command, **options):
                if not options.get("remote_mutation"):
                    return real_run(command, **options)
                options["before_submit"]()
                self.assertIn(f"--force-with-lease=refs/heads/{github.ref}:{target.candidate_sha}", command)
                self.assertEqual(command[-1], f"{refreshed}:refs/heads/{github.ref}")
                observed.append(command)
                github.feature[0]["object"]["sha"] = refreshed
                raise PublicationUncertain("GitHub accepted the revision, response lost")

            with patch.object(github, "_run", side_effect=refresh):
                with self.assertRaisesRegex(PublicationBlocked, "Tracker authority changed"):
                    github.push_branch(revision, repo, before_submit=deny_refresh)
                self.assertEqual(github.revision_branch(revision), target.candidate_sha)
                wrong_parents = replace(revision, candidate_sha=git(
                    "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit-tree", tree,
                    "-p", fresh, "-m", "candidate missing previous commit",
                ))
                with self.assertRaisesRegex(PublicationBlocked, "parent did not match"):
                    github.push_branch(wrong_parents, repo, before_submit=allow_submission)
                self.assertEqual(observed, [])
                with self.assertRaises(PublicationUncertain):
                    github.push_branch(revision, repo, before_submit=allow_submission)
                self.assertEqual(github.revision_branch(revision), refreshed)
                with self.assertRaisesRegex(PublicationBlocked, "Original feature branch changed"):
                    github.push_branch(revision, repo, before_submit=allow_submission)
                self.assertEqual(len(observed), 1)

    def test_transport_prepares_credentials_then_calls_authority_guard_before_invoking_cli(self):
        github = self.github
        client = GitHubPublisher(github.policy, gh="/bin/true")
        ordered = []
        guard_failure = OSError("Authority unavailable")

        def environment(*, authenticated):
            self.assertTrue(authenticated)
            ordered.append("prepare environment")
            return {}

        def guard():
            ordered.append("authority guard")
            raise guard_failure

        def submit(*args, **kwargs):
            ordered.append("invoke transport")
            self.assertEqual(json.loads(kwargs["input"]), {"sha": github.candidate})
            return subprocess.CompletedProcess([], 0, '{"merged": true}', "")

        with patch.object(client, "_environment", side_effect=environment), patch(
            "uif.publisher.subprocess.run", side_effect=submit,
        ) as cli:
            with self.assertRaises(OSError) as denied:
                client._api(f"{github._repo_path}/pulls/{github.number}/merge", method="PUT",
                            payload={"sha": github.candidate}, before_submit=guard)
            self.assertIs(denied.exception, guard_failure)
            cli.assert_not_called()
            self.assertEqual(ordered, ["prepare environment", "authority guard"])
            ordered.clear()
            client._api(f"{github._repo_path}/pulls/{github.number}/merge", method="PUT",
                        payload={"sha": github.candidate}, before_submit=lambda: ordered.append("authority guard"))
            cli.assert_called_once()
            self.assertEqual(ordered, ["prepare environment", "authority guard", "invoke transport"])

    def test_shutdown_signaled_during_guard_blocks_mutation_but_allows_readback(self):
        github = self.github
        client = GitHubPublisher(github.policy, gh="/bin/true")
        client.stopping = Event()
        response = subprocess.CompletedProcess([], 0, '{"merged": true}', "")
        with patch("uif.publisher.subprocess.run", return_value=response) as cli:
            with self.assertRaisesRegex(PublicationNotSubmitted, "stopping before remote submission"):
                client._api(f"{github._repo_path}/pulls/{github.number}/merge", method="PUT",
                            payload={"sha": github.candidate}, before_submit=client.stopping.set)
            cli.assert_not_called()
            self.assertEqual(client._api(f"{github._repo_path}/pulls/{github.number}"), {"merged": True})
            cli.assert_called_once()

    def test_real_cli_transport_differentiates_unavailable_reads_from_uncertain_submission(self):
        github = self.github
        client = GitHubPublisher(github.policy, gh="/bin/true")
        error = subprocess.CompletedProcess([], 1, "", "gh: confidential error (HTTP 403)")
        with patch("uif.publisher.subprocess.run", return_value=error) as command:
            with self.assertRaisesRegex(PublicationUnavailable, "HTTP 403") as read:
                client._api("user")
            self.assertNotIn("confidential", str(read.exception))
            with self.assertRaises(PublicationUncertain):
                client._api(f"repos/{github.destination}/pulls", method="POST", payload={"body": "synthetic"})
            args, kwargs = command.call_args
            self.assertIn("github.com", args[0])
            self.assertEqual(kwargs["cwd"], "/")
            self.assertEqual(json.loads(kwargs["input"]), {"body": "synthetic"})

    def test_missing_local_cli_after_submission_marker_is_definitely_unsent(self):
        github = self.github
        client = GitHubPublisher(github.policy, gh="/bin/true")
        marked = []
        with TemporaryDirectory() as directory:
            client._gh = str(Path(directory) / "missing-gh")
            with self.assertRaisesRegex(PublicationNotSubmitted, "could not launch its local CLI") as failure:
                client._api(f"{github._repo_path}/pulls", method="POST",
                            before_submit=lambda: marked.append(True))
            self.assertNotIn(directory, str(failure.exception))
            with self.assertRaises(PublicationUnavailable) as read:
                client._api(f"{github._repo_path}/pulls")
            self.assertNotIsInstance(read.exception, PublicationNotSubmitted)
        self.assertEqual(marked, [True])

    def test_timeout_after_submission_marker_remains_uncertain(self):
        github = self.github
        client = GitHubPublisher(github.policy, gh="/bin/true")
        marked = []
        with patch("uif.publisher.subprocess.run", side_effect=subprocess.TimeoutExpired("gh", 45)):
            with self.assertRaises(PublicationUncertain):
                client._api(f"{github._repo_path}/pulls", method="POST",
                            before_submit=lambda: marked.append(True))
        self.assertEqual(marked, [True])


if __name__ == "__main__":
    unittest.main()
