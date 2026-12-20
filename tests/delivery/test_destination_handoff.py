import argparse
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch


class HandoffTest(unittest.TestCase):
    def setUp(self):
        module = runpy.run_path(str(Path(__file__).resolve().parents[2] / "tools/delivery/local/settle.py"))
        self.handoff = module["handoff"]
        self.read = self.enterContext(patch.object(module["linear_destination"], "read"))
        self.write = self.enterContext(patch.object(module["linear_destination"], "settle"))
        self.verify = self.enterContext(patch.object(module["github_destination"], "verify"))
        self.read.return_value = {"state": "In Review", "assigneeId": None}
        self.write.return_value = {"state": "Done"}
        self.verify.return_value = "a" * 40
        self.args = argparse.Namespace(issue="TEST-7", uuid="issue", team="team", project="project",
            label="trial", repo="owner/repo", branch="feature/TEST-7-doc", path="docs/a.md",
            base="b" * 40, head="c" * 40, accepted_merge=None)

    def test_read_only(self):
        self.assertEqual(self.handoff(self.args)["state"], "In Review")
        self.write.assert_not_called()

    def test_explicit_receipt_and_repeat(self):
        self.args.accepted_merge = "a" * 40
        self.assertEqual(self.handoff(self.args)["state"], "Done")
        self.read.return_value = {"state": "Done", "assigneeId": None}
        self.handoff(self.args)
        self.write.assert_called_once()

    def test_missing_pr_or_stale_acceptance(self):
        self.args.accepted_merge = "e" * 40
        with self.assertRaises(RuntimeError):
            self.handoff(self.args)
        self.verify.side_effect = RuntimeError("no PR")
        with self.assertRaises(RuntimeError):
            self.handoff(self.args)
        self.write.assert_not_called()

    def test_wrong_issue(self):
        self.args.branch = "itervox/test-70"
        with self.assertRaises(ValueError):
            self.handoff(self.args)
        self.write.assert_not_called()
