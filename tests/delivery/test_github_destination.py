"""No GitHub credentials, checkout or network required."""
import os
import subprocess
import unittest
from unittest.mock import patch

from tools.delivery.local import github_destination as destination


BASE, HEAD, TREE, MERGE = (c * 40 for c in "abcd")
ARGS = ("maldous/uif", "feature/UIF-1", BASE, HEAD, "docs/example.md")
GUARD = "GitGuardian Security Checks"


def connection(*nodes):
    return {"totalCount": len(nodes), "nodes": list(nodes)}


class TransportTest(unittest.TestCase):
    @patch.dict(os.environ, {"PATH": "/bin", "GH_TOKEN": "test", "GH_HOST": "other.example",
                             "LINEAR_UIF_KEY": "private", "OPENAI_API_KEY": "private"}, clear=True)
    @patch.object(subprocess, "run")
    def test_github_only(self, run):
        run.return_value.stdout = b"{}"
        destination._read("repos/maldous/uif")
        self.assertEqual(run.call_args.args[0], ["gh", "api", "--hostname", "github.com", "repos/maldous/uif"])
        self.assertEqual(run.call_args.kwargs["env"], {"PATH": "/bin", "GH_TOKEN": "test"})


class DestinationTest(unittest.TestCase):
    def setUp(self):
        self.guard = {"name": GUARD, "status": "COMPLETED", "conclusion": "SUCCESS",
                      "checkSuite": {"app": {"databaseId": 46505}}}
        self.contexts = connection(self.guard, {"context": "other", "state": "SUCCESS"})
        self.head = {"oid": HEAD, "parents": connection({"oid": BASE}), "tree": {"oid": TREE},
                     "statusCheckRollup": {"state": "SUCCESS", "contexts": self.contexts}}
        self.merge = {"oid": MERGE, "parents": connection({"oid": BASE}, {"oid": HEAD}),
                      "tree": {"oid": TREE}}
        self.pr = {"state": "MERGED", "baseRefName": "develop", "baseRefOid": BASE,
                   "headRefName": ARGS[1], "headRefOid": HEAD, "headRepository": {"nameWithOwner": ARGS[0]},
                   "mergeCommit": self.merge, "reviewThreads": connection({"isResolved": True}),
                   "files": connection({"path": ARGS[4], "changeType": "MODIFIED"})}
        self.repo = {"nameWithOwner": ARGS[0], "object": self.head, "pullRequests": connection(self.pr)}
        self.rules = {"strict_required_status_checks_policy": True,
                      "required_status_checks": [{"context": GUARD, "integration_id": 46505}]}
        self.compare = {"status": "ahead", "merge_base_commit": {"sha": MERGE}}
        self.read = self.enterContext(patch.object(destination, "_read"))

    def verify(self):
        self.read.side_effect = [
            {"data": {"repository": self.repo}},
            [{"type": "required_status_checks", "parameters": self.rules}],
            self.compare,
        ]
        return destination.verify(*ARGS)

    def test_exact_merge_or_later_descendant(self):
        self.assertEqual(self.verify(), MERGE)
        self.assertEqual(self.read.call_args.args, (f"repos/maldous/uif/compare/{MERGE}...develop?per_page=1",))
        self.compare["status"] = "identical"
        self.assertEqual(self.verify(), MERGE)

    def test_refuse_uncertain_evidence(self):
        for target, field, value in [
            (self.repo, "pullRequests", connection()),
            (self.repo, "pullRequests", connection(self.pr, self.pr)),
            (self.pr, "state", "CLOSED"), (self.pr, "baseRefName", "main"),
            (self.pr, "headRepository", {"nameWithOwner": "fork/uif"}),
            (self.pr, "headRefName", "other"), (self.pr, "headRefOid", BASE),
            (self.pr, "baseRefOid", HEAD), (self.head, "parents", connection({"oid": TREE})),
            (self.merge, "parents", connection({"oid": BASE})),
            (self.merge, "parents", connection({"oid": HEAD}, {"oid": BASE})),
            (self.merge, "tree", {"oid": BASE}), (self.pr, "mergeCommit", None),
            (self.pr, "files", connection({"path": ARGS[4], "changeType": "RENAMED"})),
            (self.pr, "files", connection({"path": "elsewhere.md", "changeType": "MODIFIED"})),
            (self.pr["files"], "totalCount", 2),
            (self.pr, "reviewThreads", connection({"isResolved": False})),
            (self.pr["reviewThreads"], "totalCount", 101),
            (self.rules, "strict_required_status_checks_policy", False),
            (self.rules["required_status_checks"][0], "integration_id", 1),
            (self.guard["checkSuite"]["app"], "databaseId", 1),
            (self.guard, "status", "QUEUED"), (self.guard, "conclusion", "SKIPPED"),
            (self.contexts, "totalCount", 101),
            (self.contexts, "nodes", [self.guard, self.guard]),
            (self.contexts, "nodes", [{"context": GUARD, "state": "SUCCESS"}, self.guard]),
            (self.contexts, "nodes", [{"context": "other", "state": "SUCCESS"}]),
            (self.contexts, "nodes", [self.guard, {"context": "other", "state": "FAILURE"}]),
            (self.compare, "status", "diverged"), (self.compare, "merge_base_commit", {"sha": HEAD}),
        ]:
            with self.subTest(field=field, value=value), patch.dict(target, {field: value}):
                with self.assertRaises(RuntimeError):
                    self.verify()

    def test_failed_read_does_not_retry(self):
        self.read.side_effect = subprocess.TimeoutExpired("gh", 30)
        with self.assertRaises(RuntimeError):
            destination.verify(*ARGS)
        self.read.assert_called_once()
