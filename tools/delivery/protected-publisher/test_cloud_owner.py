"""Cloud source-only owner and qualification boundary tests."""
from copy import deepcopy
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
MODULE = runpy.run_path(str(HERE / "cloud_owner.py"))
REPO = MODULE["REPO"]
OWNER = {
    "id": MODULE["REPO_ID"], "full_name": REPO, "private": False,
    "owner": {"login": "maldous"}, "permissions": {"push": True},
    "delete_branch_on_merge": False, "allow_merge_commit": True,
}


class CloudOwnerTests(unittest.TestCase):
    def setUp(self):
        self.responses = {
            "user": {"id": 42, "login": "maldous"},
            "repos/" + REPO: deepcopy(OWNER),
            "repos/" + REPO + "/rules/branches/develop": [],
            "repos/" + REPO + "/branches/develop": {"name": "develop", "protected": False},
        }
        self.accessed = []

    def api(self, endpoint, **kwargs):
        self.accessed.append(endpoint)
        return self.responses[endpoint]

    def test_incumbent_scope_readonly(self):
        self.assertEqual(MODULE["check_scope"](self.api), 42)
        self.assertEqual(set(self.accessed), set(self.responses))
        self.assertFalse(any("main" in name or "deploy" in name for name in self.accessed))

    def test_wrong_owner_repo_privacy_or_existing_rules_refused(self):
        for endpoint, key, value in (
            ("user", "login", "another-owner"),
            ("repos/" + REPO, "id", 2),
            ("repos/" + REPO, "private", True),
            ("repos/" + REPO, "permissions", {"push": False}),
            ("repos/" + REPO + "/branches/develop", "protected", True),
        ):
            with self.subTest(endpoint=endpoint, key=key):
                original = self.responses[endpoint][key]
                self.responses[endpoint][key] = value
                try:
                    with self.assertRaises(SystemExit):
                        MODULE["check_scope"](self.api)
                finally:
                    self.responses[endpoint][key] = original
        self.responses["repos/" + REPO + "/rules/branches/develop"] = [{"type": "pull_request"}]
        with self.assertRaises(SystemExit):
            MODULE["check_scope"](self.api)

    def test_malformed_or_owner_only_scope_refused_before_execution(self):
        qualify = MODULE["qualification"]
        with self.assertRaisesRegex(SystemExit, "immutable"):
            qualify(lambda *_: self.fail("git used"), "develop", "a" * 40)
        old = {"AGENTS.md": ("100644", "1" * 40)}
        new = {"AGENTS.md": ("100644", "2" * 40)}
        with patch.dict(qualify.__globals__, runpy=type("Fake", (), {
                "run_path": staticmethod(lambda *_: {"files":
                    lambda _, rev: old if rev == "a" * 40 else new})})):
            with self.assertRaisesRegex(SystemExit, "scope changed"):
                qualify(lambda *_: self.fail("source read"), "a" * 40, "b" * 40)

    def test_route_reuses_existing_destination_only(self):
        destination = MODULE["destination"]
        observed = []
        def capture(*args, **kwargs):
            observed.append((args, kwargs))
            return {"tree": "a" * 40}
        with patch.dict(destination.__globals__, runpy=type("Fake", (), {
                "run_path": staticmethod(lambda *_: {"scoped_destination": capture})})):
            self.assertEqual(destination(self.api, "before", 1, "branch", "b", "h", "-", "t"), {"tree": "a" * 40})
        self.assertEqual(observed[0][1]["repo"], REPO)
        self.assertEqual(observed[0][1]["paths_scope"], MODULE["PATHS"])
        self.assertEqual(observed[0][1]["issue"], "UIF-1653")
        self.assertEqual(MODULE["ISSUE_ID"], "38952c5c-6764-445b-b7a6-aa926b5f2074")
        self.assertEqual(MODULE["PROJECT_ID"], "b434235f-cc3f-4077-b031-1ff52d7b63cf")
        with self.assertRaises(TypeError):
            destination(self.api, "before", 1, "branch", "b", "h", "-", "t", issue="UIF-1234")


if __name__ == "__main__":
    unittest.main()
