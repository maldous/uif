import json
import os
import subprocess
import unittest
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from uif.ops_git import GitSource
from uif.ops_github import GitHubSource
from uif.ops_gitlinks import evidence_link
from uif.ops_sources import LinearSource, Sources
from uif.ops_uat import AcceptanceSource
from uif.tracker import LinearConflict

BASE = "a" * 40
HEAD = "b" * 40
STAMP = "2026-12-29T00:00:00+00:00"
REPO = "example/portfolio"
WORKSPACE = "sample-workspace"
LINEAR_HOST = "linear.app"


def commit(root: Path, *args: str) -> str:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return subprocess.check_output(
        ["git", *args], cwd=root, env=env, text=True, stderr=subprocess.DEVNULL,
    ).strip()


class GitSourceTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        commit(self.root, "init", "-q")
        commit(self.root, "config", "user.name", "Source Fixture")
        commit(self.root, "config", "user.email", "source@example.test")
        (self.root / "src").mkdir()
        (self.root / "src" / "demo.txt").write_text("before\n")
        commit(self.root, "add", "-A")
        commit(self.root, "commit", "-qm", "fixture base")
        self.base = commit(self.root, "rev-parse", "HEAD")
        (self.root / "src" / "demo.txt").write_text("after\n")
        (self.root / "src" / ".env.local").write_text("fixture_only\n")
        (self.root / "src" / "binary").write_bytes(b"\x00bad")
        (self.root / "src" / "oversize.txt").write_text("z" * (49 * 1024))
        (self.root / "src" / "linked").symlink_to("/etc/passwd")
        (self.root / "src" / "contains-value.txt").write_text('password = "synthetic_fixture_value"\n')
        (self.root / "outside.txt").write_text("unapproved\n")
        commit(self.root, "add", "-A")
        commit(self.root, "commit", "-qm", "fixture current")
        self.head = commit(self.root, "rev-parse", "HEAD")
        self.revisions = {self.base, self.head}
        self.source = GitSource(self.root, revisions=lambda: self.revisions, paths={"src/"})

    def test_checkout_provenance_must_still_match_grant(self):
        commit(self.root, "remote", "add", "origin", "https://github.com/sample/project.git")
        bound = GitSource(self.root, revisions=self.revisions, paths=["src/"],repository="sample/project")
        self.assertTrue(bound.list_files(self.head)["items"])
        commit(self.root, "remote","set-url","origin","https://github.com/sample/other.git")
        with self.assertRaises(PermissionError):
            bound.list_files(self.head)

    def test_immutable_snapshot_and_diff(self):
        (self.root / "src" / "demo.txt").write_text("dirty worktree\n")
        result = self.source.list_files(self.head)
        self.assertEqual([item["path"] for item in result["items"]], [
            "src/binary", "src/contains-value.txt", "src/demo.txt", "src/oversize.txt",
        ])
        self.assertTrue(self.source.list_files(self.head, "src/")["items"])
        self.assertEqual(self.source.read_file(self.head, "src/demo.txt")["content"], "after\n")
        revisions = self.source.get_file_history(self.head, "src/demo.txt")["items"]
        self.assertEqual([item["revision"] for item in revisions], [self.head, self.base])
        diff = {item["path"]: item for item in self.source.inspect_diff(self.base, self.head)["items"]}
        self.assertIn("-before\n+after\n", diff["src/demo.txt"]["patch"])
        self.assertEqual(diff["src/binary"]["state"], "binary")
        self.assertEqual(diff["src/oversize.txt"]["state"], "oversize")
        self.assertEqual(diff["src/contains-value.txt"]["state"], "restricted")
        self.assertNotIn("src/.env.local", diff)
        self.assertNotIn("src/linked", diff)
        self.assertNotIn("outside.txt", diff)

    def test_rejects_invalid_paths_sensitive_blobs_and_outside_revisions(self):
        for path in ("../outside", "/etc/passwd", "src//demo.txt", "src/../outside.txt"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.source.read_file(self.head, path)
        for path in ("outside.txt", "src/.env.local", "src/contains-value.txt"):
            with self.subTest(path=path), self.assertRaises(PermissionError):
                self.source.read_file(self.head, path)
        with self.assertRaises(LookupError):
            self.source.read_file(self.head, "src/linked")
        with self.assertRaises(ValueError):
            self.source.inspect_diff(self.base, "HEAD")
        tree = commit(self.root, "rev-parse", "HEAD^{tree}")
        self.revisions.add(tree)
        with self.assertRaises(LookupError):
            self.source.list_files(tree)
        self.revisions.remove(self.head)
        with self.assertRaises(PermissionError):
            self.source.list_files(self.head)


class GitHubSourceTests(unittest.TestCase):
    def setUp(self):
        self.paths = []
        self.revision = HEAD
        self.report_revision = HEAD
        self.root = f"/repos/{REPO}"
        self.github = GitHubSource(
            REPO, lambda: self.revision, request=self.request, deployment_hosts={"preview.example.test"},
        )

    def request(self, path):
        self.paths.append(path)
        routes = {
            "/pulls/12": {
                "number": 12, "title": "Review source", "state": "open", "body": "private raw PR body",
                "base": {"repo": {"full_name": REPO}, "sha": BASE}, "head": {"sha": HEAD},
            },
            f"/actions/runs?head_sha={HEAD}&per_page=50": {
                "total_count": 1, "workflow_runs": [{
                    "id": 4, "run_attempt": 2, "repository": {"full_name": REPO}, "head_sha": self.report_revision,
                    "status": "completed", "conclusion": "success", "logs_url": "private",
                }],
            },
            f"/commits/{HEAD}/check-runs?filter=latest&per_page=50": {
                "total_count": 53, "check_runs": [{
                    "id": 5, "head_sha": HEAD, "status": "completed", "conclusion": "failure",
                    "html_url": "https://outside.example.test/check", "output": {"text": "private"},
                }],
            },
            f"/deployments?sha={HEAD}&per_page=8": [{
                "id": 7, "sha": HEAD, "environment": "preview", "payload": {"private": "value"},
            }],
            "/deployments/7/statuses?per_page=1": [{
                "id": 9, "state": "success", "environment": "preview",
                "environment_url": "https://preview.example.test/show",
            }],
        }
        return routes[path.removeprefix(self.root)]

    def test_exact_repository_results_and_metadata_projection(self):
        pull = self.github.get_pull_request(12)
        self.assertEqual((pull["base"], pull["head"]), (BASE, HEAD))
        self.assertNotIn("body", pull)
        workflow = self.github.get_workflow_results()
        self.assertTrue(workflow["truncated"])
        self.assertEqual([item["conclusion"] for item in workflow["items"]], ["success", "failure"])
        self.assertIsNone(workflow["items"][1]["url"])
        self.assertNotIn("output", str(workflow))
        deploy = self.github.get_deployment_evidence()["items"][0]
        self.assertEqual(deploy["status_id"], 9)
        self.assertEqual(deploy["url"], "https://preview.example.test/show")
        self.assertNotIn("payload", deploy)
        with self.assertRaises(ValueError):
            self.github.get_pull_request(True)

    def test_wrong_or_changed_revision_is_never_current(self):
        self.report_revision = BASE
        with self.assertRaisesRegex(RuntimeError, "revision differs"):
            self.github.get_workflow_results()
        self.report_revision = HEAD
        current = iter([HEAD, BASE])
        adapter = GitHubSource(REPO, lambda: next(current), request=self.request)
        self.assertEqual(adapter.get_deployment_evidence()["state"], "invalidated")
        self.revision = None
        self.assertEqual(self.github.get_workflow_results()["state"], "unavailable")

    def test_links_reject_unsafe_origins_and_tokens(self):
        hosts = {"preview.example.test"}
        for value in (
            "//preview.example.test/page", "https://preview.example.test.evil.test/path",
            "https://preview.example.test@evil.test/page", "https://preview.example.test:8443/page",
            "https://preview.example.test/page?token=secret", "https://preview.example.test/page#token",
            "https://preview.example.test/%2Fexample", "https://preview.example.test/%2e%2e/private",
            "https://preview.example.test/\npage", "https://preview.example.test/.%2e/page",
        ):
            with self.subTest(value=value):
                self.assertIsNone(evidence_link(value, hosts))
        self.assertEqual(evidence_link("https://preview.example.test/", hosts), "https://preview.example.test/")


class AcceptanceSourceTests(unittest.TestCase):
    def setUp(self):
        self.target = {
            "repository": REPO, "branch": "develop", "revision": HEAD,
            "artifact": "c" * 64, "deployment": "preview.2",
        }
        self.receipt = {
            **self.target, "criterion": "operator-review", "id": "review.1",
            "observed_at": STAMP, "verdict": "passed", "url": "https://approved.example.test/review",
        }
        self.receipts = [self.receipt]
        self.acceptance = AcceptanceSource(
            current=lambda: self.target, receipts=lambda: self.receipts,
            required={"operator-review"}, link_hosts={"approved.example.test"},
            now=lambda: datetime.fromisoformat(STAMP),
        )

    def reviewed_restart(self, criterion="D27", scope="offline-qualification"):
        self.receipt["criterion"] = criterion
        self.target["deployment"] = "preview.3"
        encoded = json.dumps(self.receipt, sort_keys=True, separators=(",", ":")).encode()
        self.decision = {
            "scope": scope, "owner": "owner.1", "reference": "decision.1",
            "reason": "The reviewed claim concerns only the original immutable evidence.",
            "receipt_sha256": sha256(encoded).hexdigest(), "reviewed_at": STAMP,
            "expires_at": "2026-12-30T00:00:00+00:00",
        }
        self.now = datetime.fromisoformat(STAMP)
        return AcceptanceSource(
            current=lambda: self.target, receipts=lambda: self.receipts,
            required={criterion}, reuse={criterion: self.decision}, now=lambda: self.now,
        )

    def test_reviewed_original_survives_only_equivalent_restarts(self):
        for criterion, scope in (("D27", "offline-qualification"),
                                 ("morgan-canceled-issue-readback", "original-cancellation")):
            source = self.reviewed_restart(criterion, scope)
            for deployment in ("preview.3", "preview.4"):
                self.target["deployment"] = deployment
                result = source.get_acceptance()
                self.assertTrue(result["accepted"])
                item = result["items"][0]
                self.assertEqual(item["reuse"]["original_deployment"], "preview.2")
                self.assertEqual(item["reuse"]["reference"], "decision.1")
                self.assertEqual(item["receipt"], "review.1")
            for key, changed in (("repository", "other/repo"), ("branch", "other"),
                                 ("revision", BASE), ("artifact", "e" * 64)):
                with self.subTest(key=key), patch.dict(self.target, {key: changed}):
                    self.assertFalse(source.get_acceptance()["accepted"])

    def test_no_implicit_or_unjustified_reuse(self):
        source = self.reviewed_restart()
        plain = AcceptanceSource(current=lambda: self.target, receipts=lambda: self.receipts, required={"D27"})
        self.assertEqual(plain.get_acceptance()["state"], "invalidated")
        for key, value in (("scope", "original-cancellation"), ("owner", ""), ("reason", " "),
                           ("reference", ""), ("reviewed_at", "2026-12-29T01:00:00Z"),
                           ("expires_at", STAMP), ("receipt_sha256", "0" * 64)):
            with self.subTest(key=key), patch.dict(self.decision, {key: value}):
                self.assertFalse(source.get_acceptance()["accepted"])
        self.receipt["url"] = "https://approved.example.test/changed"
        self.assertFalse(source.get_acceptance()["accepted"])
        for criterion in ("morgan-29-request-status", "go-live", "unknown"):
            self.assertFalse(self.reviewed_restart(criterion).get_acceptance()["accepted"])

    def test_review_does_not_override_expiry_failure_conflict_or_newer_evidence(self):
        self.receipt["expires_at"] = "2026-12-29T01:00:00Z"
        source = self.reviewed_restart()
        self.now += timedelta(hours=1)
        self.assertEqual(source.get_acceptance()["state"], "stale")
        self.now -= timedelta(minutes=30)
        other = dict(self.receipt, id="other", verdict="failed", **self.target)
        self.receipts.append(other)
        self.assertEqual(source.get_acceptance()["state"], "conflicting")
        other["observed_at"] = self.now.isoformat()
        self.assertEqual(source.get_acceptance()["state"], "failed")
        self.target["deployment"] = "preview.4"
        self.assertFalse(source.get_acceptance()["accepted"])
        other["verdict"] = "passed"
        self.assertEqual(source.get_acceptance()["state"], "invalidated")

    def test_current_verified_receipt_and_changes_for_each_target_identity(self):
        result = self.acceptance.get_acceptance()
        self.assertTrue(result["accepted"])
        self.assertEqual(result["items"][0]["receipt"], "review.1")
        for field, value in (
            ("branch", "feature/other"), ("revision", BASE), ("artifact", "d" * 64), ("deployment", "preview.3"),
        ):
            old = self.target[field]
            with self.subTest(field=field):
                self.target[field] = value
                self.assertEqual(self.acceptance.get_acceptance()["state"], "invalidated")
                self.target[field] = old

    def test_missing_conflicting_failed_and_mid_read_change(self):
        self.receipts.clear()
        self.assertEqual(self.acceptance.get_acceptance()["state"], "missing")
        self.receipts.extend((self.receipt, {**self.receipt, "id": "review.2", "verdict": "failed"}))
        self.assertEqual(self.acceptance.get_acceptance()["state"], "conflicting")
        self.receipts.pop(0)
        self.assertEqual(self.acceptance.get_acceptance()["state"], "failed")
        targets = iter([self.target, {**self.target, "deployment": "preview.3"}])
        source = AcceptanceSource(current=lambda: next(targets), receipts=lambda: self.receipts,
                                  required={"operator-review"})
        self.assertEqual(source.get_acceptance()["state"], "invalidated")

    def test_receipt_that_expires_during_target_readback_is_stale(self):
        observed = datetime.fromisoformat(STAMP)
        expires = observed + timedelta(seconds=1)
        self.receipt["expires_at"] = expires.isoformat()
        target_reads = 0

        def current():
            nonlocal target_reads
            target_reads += 1
            return self.target

        source = AcceptanceSource(
            current=current, receipts=lambda: self.receipts, required={"operator-review"},
            now=lambda: expires if target_reads == 2 else observed,
        )
        result = source.get_acceptance()
        self.assertEqual(result["state"], "stale")
        self.assertFalse(result["accepted"])


class LinearFixture:
    def __init__(self):
        self.project = str(uuid4())
        self.second_project = str(uuid4())
        self.private_project = str(uuid4())
        self.issue = str(uuid4())
        self.blocker = str(uuid4())
        self.external = str(uuid4())
        self.owner = str(uuid4())
        self.workspace = str(uuid4())
        self.viewer = str(uuid4())
        self.wrong_workspace = False
        self.requests = []
        self.binding = {
            self.project: {"repository": REPO, "enrolled": True, "holds": ["preserve original owner"]},
            self.second_project: {"repository": None, "enrolled": False, "holds": []},
        }

    def issue_ref(self, issue, project, *, state="started"):
        return {
            "id": issue, "identifier": "ISSUE-" + str(42), "project": {"id": project},
            "state": {"name": state, "type": state},
            "url": f"https://{LINEAR_HOST}/{WORKSPACE}/issue/example",
        }

    def _request(self, query, variables):
        self.requests.append((query, variables))
        self.assert_read(query)
        workspace = str(uuid4()) if self.wrong_workspace else self.workspace
        data = {
            "organization": {"id": workspace, "urlKey": WORKSPACE, "archivedAt": None},
            "viewer": {"id": self.viewer, "active": True, "organization": {"id": workspace}},
        }
        project = {
            "id": self.project, "name": "Factual workspace project", "archivedAt": None,
            "status": {"name": "In progress", "type": "started"},
        }
        empty = {"hasNextPage": False, "endCursor": None}
        if "OperationsProjects" in query:
            if variables["after"] is None:
                data["projects"] = {
                    "nodes": [project], "pageInfo": {"hasNextPage": True, "endCursor": "next"},
                }
            else:
                data["projects"] = {
                    "nodes": [{**project, "id": self.second_project, "name": "Unenrolled portfolio"}],
                    "pageInfo": empty,
                }
        elif "OperationsProject" in query:
            data["project"] = project
        else:
            data["issue"] = {
                **self.issue_ref(self.issue, self.project), "title": "Observed issue", "updatedAt": STAMP,
                "archivedAt": None, "assignee": {"id": self.owner}, "parent": None,
            }
            if "inverseRelations" in query:
                data["issue"]["inverseRelations"] = {
                    "nodes": [
                        {"id": str(uuid4()), "type": "blocks", "relatedIssue": {"id": self.issue},
                         "issue": self.issue_ref(self.blocker, self.project, state="canceled")},
                        {"id": str(uuid4()), "type": "blocks", "relatedIssue": {"id": self.issue},
                         "issue": self.issue_ref(self.external, self.private_project)},
                    ], "pageInfo": empty,
                }
            if " relations(" in query:
                data["issue"]["relations"] = {"nodes": [], "pageInfo": empty}
        return data, {}

    @staticmethod
    def assert_read(query):
        if not query.startswith("query "):
            raise AssertionError("Unexpected tracker write")


class SourcesTests(unittest.TestCase):
    def test_disabled_operations_and_projected_integration_states(self):
        calls = []
        sources = Sources(integrations={
            "sentry": lambda: calls.append("sentry"),
            "provider": lambda: {"state": "available", "observed_at": STAMP, "token": "private"},
        })
        self.assertFalse(sources.call("get_acceptance", {})["accepted"])
        self.assertEqual(sources.call("list_projects", {})["items"], [])
        with self.assertRaises(LookupError):
            sources.call("create_issue", {})
        integrations = {item["name"]: item for item in sources.call("get_integrations", {})["items"]}
        self.assertEqual(integrations["sentry"]["state"], "disabled")
        self.assertEqual(integrations["provider"]["state"], "available")
        self.assertNotIn("token", integrations["provider"])
        self.assertEqual(calls, [])

    def test_linear_pagination_projection_works_with_live_grants(self):
        fixture = LinearFixture()
        source = LinearSource(
            fixture, workspace_id=fixture.workspace, viewer_id=fixture.viewer, bindings=lambda: fixture.binding,
        )
        result = source.list_projects()
        self.assertEqual(result["state"], "observed")
        self.assertEqual([item["id"] for item in result["items"]], [fixture.project, fixture.second_project])
        self.assertFalse(result["items"][1]["enrolled"])
        self.assertEqual(source.get_project_status(fixture.project)["holds"], ["preserve original owner"])
        issue = source.get_issue_status(fixture.issue)
        self.assertEqual(issue["assignee"], fixture.owner)
        self.assertEqual(issue["dependencies"][0]["id"], fixture.blocker)
        self.assertTrue(issue["dependencies"][0]["unresolved"])
        self.assertEqual(issue["dependencies"][1]["state"], "restricted")
        self.assertNotIn(fixture.external, str(issue))
        with self.assertRaises(PermissionError):
            source.get_project_status(fixture.private_project)
        with self.assertRaises(ValueError):
            source.get_issue_status("DISPLAY-" + str(1))
        fixture.wrong_workspace = True
        with self.assertRaises(LinearConflict):
            source.list_projects()


if __name__ == "__main__":
    unittest.main()
