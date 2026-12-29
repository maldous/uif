"""Offline coverage for repository-scoped GitHub evidence supplements."""

import unittest
from unittest.mock import patch

from uif.ops_github import GitHubSource

REPO = "sample/project"
ROOT = f"/repos/{REPO}"
API = "https://api.github.com" + ROOT
HEAD = "a" * 40
BASE = "b" * 40
PULL = "/pulls/42"
REVIEWS = PULL + "/reviews?per_page=50"
COMMENTS = PULL + "/comments?per_page=50"
RUNS = f"/actions/runs?head_sha={HEAD}&per_page=50"
CHECKS = f"/commits/{HEAD}/check-runs?filter=latest&per_page=50"
JOBS = "/actions/runs/3/attempts/2/jobs?per_page=10"
DEPLOYS = f"/deployments?sha={HEAD}&per_page=8"
RELEASES = "/releases?per_page=8"
TAGS = "/tags?per_page=50"
START = "2026-01-01T00:00:00Z"
END = "2026-01-01T00:02:03Z"


class GitHubEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.paths = []
        self.head = HEAD
        self.run = {
            "id": 3, "workflow_id": 9, "run_attempt": 2, "head_sha": HEAD,
            "repository": {"full_name": REPO}, "check_suite_id": 11,
        }
        self.job = {
            "id": 6, "run_id": 3, "run_attempt": 2, "head_sha": HEAD, "runner_id": 7,
            "url": API + "/actions/jobs/6", "check_run_url": API + "/check-runs/10",
            "started_at": START, "completed_at": END, "runner_name": "private",
            "runner_group_name": "private", "steps": [{"name": "private"}],
        }
        self.review = {
            "id": 8, "pull_request_url": API + PULL, "state": "CHANGES_REQUESTED",
            "commit_id": BASE, "submitted_at": START, "body": "private", "user": {"login": "private"},
        }
        self.comment = {
            "id": 5, "pull_request_url": API + PULL, "commit_id": HEAD,
            "body": "private", "path": "private", "diff_hunk": "private",
        }
        self.release = {
            "id": 10, "url": API + "/releases/10", "tag_name": "v1",
            "draft": False, "prerelease": False, "published_at": START, "body": "private",
            "target_commitish": "main", "assets": [{"browser_download_url": "private"}],
        }
        self.routes = {
            PULL: {
                "number": 42, "base": {"repo": {"full_name": REPO}, "sha": BASE},
                "head": {"sha": HEAD}, "body": "private",
            },
            REVIEWS: [self.review],
            COMMENTS: [self.comment, self.comment | {"id": 6, "in_reply_to_id": 5}],
            RUNS: {"total_count": 1, "workflow_runs": [self.run]},
            CHECKS: {"total_count": 1, "check_runs": [{
                "head_sha": HEAD, "id": 10, "app": {"id": 8}, "check_suite": {"id": 11},
                "started_at": START, "completed_at": END, "output": {"summary": "private"},
            }]},
            JOBS: {"total_count": 1, "jobs": [self.job]},
            DEPLOYS: [],
            RELEASES: [self.release],
            TAGS: [{"name": "v1", "commit": {"sha": HEAD, "url": API + "/commits/" + HEAD}}],
        }
        self.reader = GitHubSource(REPO, lambda: self.head, request=self.request)

    def request(self, path):
        self.assertTrue(path.startswith(ROOT + "/"))
        key = path.removeprefix(ROOT)
        self.paths.append(key)
        self.assertIn(key, self.routes)
        response = self.routes[key]
        if isinstance(response, Exception):
            raise response
        return response() if callable(response) else response

    def test_ambiguous_secondary_records_do_not_become_evidence(self):
        self.routes[REVIEWS] = [self.review, self.review]
        self.routes[COMMENTS] = [self.comment | {"pull_request_url": API + "/pulls/43"}]
        result = self.reader.get_pull_request(42)
        self.assertEqual(result["reviews"]["state"], "unavailable")
        self.assertEqual(result["threads"]["state"], "unavailable")
        self.routes[JOBS] = {"total_count": 2, "jobs": [self.job, self.job]}
        self.assertEqual(self.reader.get_workflow_results()["items"][0]["jobs"]["state"], "unavailable")

    def test_credential_transport_denial_does_not_request_another_grant(self):
        with patch("uif.ops_github.HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 403
            reader = GitHubSource(REPO, lambda: HEAD, token=lambda: "fixture")
            with self.assertRaises(PermissionError):
                reader.get_pull_request(42)
            request = connection.return_value.request
            self.assertEqual(request.call_count, 1)
            self.assertEqual(request.call_args.args, ("GET", ROOT + PULL))

    def test_unreadable_second_pr_observation_never_attaches_reviews(self):
        def get_pull():
            if self.paths.count(PULL) > 1:
                raise PermissionError("private")
            return before
        before = self.routes[PULL]
        self.routes[PULL] = get_pull
        result = self.reader.get_pull_request(42)
        self.assertEqual(result["state"], "denied")
        self.assertNotIn("reviews", result)
        self.assertNotIn("private", str(result))

    def test_draft_and_unverified_publication_status_do_not_imply_release(self):
        self.release["draft"] = True
        self.assertEqual(self.reader.get_deployment_evidence()["releases"]["items"], [])
        self.release.pop("draft")
        self.assertEqual(self.reader.get_deployment_evidence()["releases"]["state"], "unavailable")

    def test_pr_evidence_has_exact_identity_and_no_implicit_resolution(self):
        result = self.reader.get_pull_request(42)
        self.assertEqual(self.paths, [PULL, REVIEWS, COMMENTS, PULL])
        self.assertNotIn("private", str(result))
        review, = result["reviews"]["items"]
        self.assertEqual((review["revision"], review["state"]), (BASE, "CHANGES_REQUESTED"))
        thread, = result["threads"]["items"]
        self.assertEqual((thread["root_comment_id"], thread["observed_replies"]), (5, 1))
        self.assertIsNone(thread["resolved"])
        self.assertFalse(result["threads"]["truncated"])

    def test_pr_changes_mid_read_discard_every_supplement(self):
        before = self.routes[PULL]
        responses = iter([before, before | {"head": {"sha": BASE}}])
        self.routes[PULL] = lambda: next(responses)
        result = self.reader.get_pull_request(42)
        self.assertEqual(result["state"], "invalidated")
        self.assertNotIn("reviews", result)
        self.assertNotIn("threads", result)

    def test_wrong_pr_or_unseen_thread_root_does_not_imply_complete_data(self):
        self.review["pull_request_url"] = API + "/pulls/43"
        self.routes[COMMENTS] = self.routes[COMMENTS][1:]
        result = self.reader.get_pull_request(42)
        self.assertEqual(result["reviews"]["state"], "unavailable")
        self.assertTrue(result["threads"]["truncated"])
        self.assertFalse(result["threads"]["items"][0]["root_observed"])
        self.routes[COMMENTS] = [self.comment | {"id": i} for i in range(1, 51)]
        self.assertTrue(self.reader.get_pull_request(42)["threads"]["truncated"])

    def test_read_deadline_and_missing_grants_preserve_primary_data(self):
        with patch("uif.ops_github.monotonic", side_effect=[0, 0, 1, 5, 5]):
            result = self.reader.get_pull_request(42)
        self.assertEqual(self.paths, [PULL])
        self.assertEqual(result["head"], HEAD)
        self.assertEqual(result["threads"]["state"], "unavailable")
        self.routes[JOBS] = PermissionError("private")
        result = self.reader.get_workflow_results()
        self.assertEqual(result["items"][0]["jobs"]["state"], "denied")
        self.assertNotIn("private", str(result))

    def test_late_primary_read_stops_before_follow_up(self):
        for method, args, path, latency in (
            (self.reader.get_pull_request, (42,), PULL, 5),
            (self.reader.get_workflow_results, (), RUNS, 9),
            (self.reader.get_workflow_results, (), RUNS, 4.1),
            (self.reader.get_deployment_evidence, (), DEPLOYS, 37),
        ):
            self.paths.clear()
            with self.subTest(path=path, latency=latency), patch(
                "uif.ops_github.monotonic", side_effect=[0, 0, latency]
            ):
                self.assertEqual(method(*args)["state"], "unavailable")
                self.assertEqual(self.paths, [path])

    def test_expired_shared_budget_prevents_follow_up(self):
        with patch("uif.ops_github.monotonic", side_effect=[0, 0, 3.9, 8.1]):
            self.assertEqual(self.reader.get_workflow_results()["state"], "unavailable")
            self.assertEqual(self.paths, [RUNS])

    def test_late_check_and_status_do_not_supply_success(self):
        self.routes[DEPLOYS] = [{"id": 7, "sha": HEAD}]
        status_path = "/deployments/7/statuses?per_page=1"
        self.routes[status_path] = [{"id": 8, "state": "success"}]
        for method, expected in (
            (self.reader.get_workflow_results, [RUNS, CHECKS]),
            (self.reader.get_deployment_evidence, [DEPLOYS, status_path]),
        ):
            self.paths.clear()
            with self.subTest(paths=expected), patch(
                "uif.ops_github.monotonic", side_effect=[0, 0, 1, 1, 5.1]
            ):
                result = method()
            self.assertEqual(result["state"], "unavailable")
            self.assertEqual(result["items"], [])
            self.assertEqual(self.paths, expected)

    def test_wrong_check_suite_or_job_parent_is_not_a_match(self):
        check = self.routes[CHECKS]["check_runs"][0]
        check["check_suite"]["id"] = 999
        self.assertEqual(self.reader.get_workflow_results()["items"][0]["jobs"]["state"], "unavailable")
        check["check_suite"] = {}
        result = self.reader.get_workflow_results()
        self.assertIsNone(result["items"][0]["jobs"]["items"][0]["check_id"])
        self.job["run_url"] = API + "/actions/runs/4"
        self.assertEqual(self.reader.get_workflow_results()["items"][0]["jobs"]["state"], "unavailable")

    def test_duplicate_check_or_job_association_fails_closed(self):
        checks = self.routes[CHECKS]
        checks["check_runs"].append(dict(checks["check_runs"][0]))
        checks["total_count"] = 2
        with self.assertRaises(RuntimeError):
            self.reader.get_workflow_results()
        checks["check_runs"].pop()
        self.routes[JOBS] = {
            "total_count": 2,
            "jobs": [self.job, self.job | {"id": 9, "url": API + "/actions/jobs/9"}],
        }
        self.assertEqual(self.reader.get_workflow_results()["items"][0]["jobs"]["state"], "unavailable")

    def test_wrong_run_suite_link_and_duplicate_claims_across_runs(self):
        self.run["check_suite_url"] = API + "/check-suites/999"
        with self.assertRaises(RuntimeError):
            self.reader.get_workflow_results()
        self.run.pop("check_suite_url")
        self.routes[RUNS] = {"total_count": 2, "workflow_runs": [self.run, self.run | {"id": 4}]}
        self.routes[JOBS.replace("/3/", "/4/")] = {
            "total_count": 1, "jobs": [self.job | {"id": 7, "url": API + "/actions/jobs/7", "run_id": 4}],
        }
        result = self.reader.get_workflow_results()
        for run in result["items"][:2]:
            self.assertEqual(run["jobs"]["state"], "unavailable")

    def test_conflicting_deployment_links_or_ids_cannot_report_success(self):
        path = "/deployments/7/statuses?per_page=1"
        deployment = API + "/deployments/7"
        self.routes[DEPLOYS] = [{
            "id": 7, "sha": HEAD, "url": deployment, "environment": "preview",
            "statuses_url": deployment + "/statuses",
        }]
        status = {
            "id": 8, "deployment_id": 7, "deployment_url": deployment, "environment": "preview",
            "url": deployment + "/statuses/8", "state": "success",
        }
        self.routes[path] = [status]
        self.assertEqual(self.reader.get_deployment_evidence()["items"][0]["status"], "success")
        for changes in (
            {"deployment_id": 99},
            {"deployment": {"id": 99}},
            {"deployment_url": API + "/deployments/99"},
            {"url": API + "/deployments/99/statuses/8"},
            {"repository_url": API + "-other"},
        ):
            self.routes[path] = [status | changes]
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                self.reader.get_deployment_evidence()

    def test_run_attempt_check_and_duration_without_runner_details(self):
        result = self.reader.get_workflow_results()
        self.assertEqual(self.paths, [RUNS, CHECKS, JOBS])
        self.assertNotIn("private", str(result))
        run, check = result["items"]
        self.assertEqual((run["workflow_id"], run["suite_id"], run["attempt"]), (9, 11, 2))
        self.assertEqual((check["suite_id"], check["app_id"]), (11, 8))
        job, = run["jobs"]["items"]
        self.assertEqual(job["check_id"], check["id"])
        self.assertTrue(job["runner_assigned"])
        self.assertEqual((job["duration_seconds"], check["duration_seconds"]), (123, 123))
        self.job.update(started_at=END, completed_at=START)
        self.assertIsNone(self.reader.get_workflow_results()["items"][0]["jobs"]["items"][0]["duration_seconds"])

    def test_mismatched_job_evidence_is_withheld(self):
        for changes in ({"head_sha": BASE}, {"run_id": 4}, {"run_attempt": 1},
                        {"url": API + "/actions/jobs/7"}, {"check_run_url": "https://other.example/10"}):
            with self.subTest(changes=changes):
                self.routes[JOBS]["jobs"] = [self.job | changes]
                jobs = self.reader.get_workflow_results()["items"][0]["jobs"]
                self.assertEqual(jobs["state"], "unavailable")
                self.assertEqual(jobs["items"], [])

    def test_job_sampling_and_pagination_are_explicit(self):
        self.routes[RUNS] = {"workflow_runs": [self.run | {"id": i} for i in range(3, 7)], "total_count": 4}
        self.routes[JOBS]["total_count"] = 11
        for i in (4, 5):
            self.routes[JOBS.replace("/3/", f"/{i}/")] = {"jobs": [], "total_count": 0}
        runs = self.reader.get_workflow_results()["items"]
        self.assertTrue(runs[0]["jobs"]["truncated"])
        self.assertEqual(runs[3]["jobs"]["state"], "not_sampled")
        self.assertEqual(len(self.paths), 5)

    def test_release_requires_published_exact_tag_not_target_commitish(self):
        result = self.reader.get_deployment_evidence()
        self.assertNotIn("private", str(result))
        self.assertEqual(self.paths, [DEPLOYS, RELEASES, TAGS])
        self.assertEqual(result["releases"]["items"][0]["revision"], HEAD)
        self.release["target_commitish"] = HEAD
        self.routes[TAGS][0]["commit"] = {"sha": BASE, "url": API + "/commits/" + BASE}
        self.assertEqual(self.reader.get_deployment_evidence()["releases"]["items"], [])
        self.routes[TAGS] = []
        self.assertTrue(self.reader.get_deployment_evidence()["releases"]["truncated"])
        self.release["url"] = "https://other.example/releases/10"
        self.assertEqual(self.reader.get_deployment_evidence()["releases"]["state"], "unavailable")

    def test_release_readback_invalidates_on_revision_change(self):
        def switch():
            self.head = BASE
            return []
        self.routes[TAGS] = switch
        result = self.reader.get_deployment_evidence()
        self.assertEqual(result["state"], "invalidated")
        self.assertNotIn("releases", result)

    def test_release_reads_never_displace_deployment_statuses(self):
        self.routes[DEPLOYS] = [{"id": i, "sha": HEAD} for i in range(1, 9)]
        for i in range(1, 9):
            self.routes[f"/deployments/{i}/statuses?per_page=1"] = []
        result = self.reader.get_deployment_evidence()
        self.assertEqual(len(self.paths), 9)
        self.assertEqual(result["releases"]["state"], "not_sampled")
