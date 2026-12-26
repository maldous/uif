"""Regression coverage for generic project/issue identity admission."""
import ast
import copy
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import re
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "white_room"))
from remote_evidence import ProjectScope, Target, reconstruct


TEAM = "12345678-1234-1234-1234-123456789abc"
WORKSPACE = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
PROJECT = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
ISSUE_UUID = "cccccccc-cccc-cccc-cccc-cccccccccccc"
NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)


class ScopedReader:
    """Synthetic current readback, fixed to the original target identity."""
    def __init__(self):
        commit = "a" * 40
        self.responses = {
            "github.branch": {"name": "develop", "commit": {"sha": commit}},
            "github.commit": {"sha": commit, "tree": {"sha": "b" * 40}},
            "github.pr": {
                "number": 1, "merged": True, "state": "closed", "merge_commit_sha": commit,
                "base": {"repo": {"full_name": "maldous/uif"}, "ref": "develop", "sha": "b" * 40},
                "head": {"sha": commit},
            },
            "github.compare": {
                "status": "identical", "base_commit": {"sha": commit},
                "merge_base_commit": {"sha": commit}, "commits": [],
            },
            "linear.issue": {
                "id": "UIF-1632", "uuid": ISSUE_UUID, "workspaceId": WORKSPACE,
                "teamId": TEAM, "projectId": PROJECT, "assigneeId": None,
                "statusType": "backlog", "title": "Synthetic", "description": "Synthetic only",
                "updatedAt": NOW.isoformat(), "relations": {"blockedBy": []},
                "relations_complete": True,
            },
        }

    def read(self, kind, _target):
        return copy.deepcopy(self.responses[kind])


class SharedProjectIssueIdentityTests(unittest.TestCase):
    def setUp(self):
        self.scope = ProjectScope(
            "maldous/uif", "develop", "uif", "cloud", WORKSPACE, TEAM,
            PROJECT, "UIF",
        )
        self.target = Target(
            "d" * 64, "a" * 40, "UIF-1632", TEAM, PROJECT, 1,
            scope=self.scope, issue_uuid=ISSUE_UUID,
        )

    def test_explicit_scope_rejects_each_cross_project_or_issue_substitution(self):
        variants = (
            {"repository": "maldous/offmenu"},
            {"ref": "main"},
            {"project": "offmenu"},
            {"profile": "foo"},
            {"linear_team_id": "dddddddd-dddd-dddd-dddd-dddddddddddd"},
            {"linear_project_id": "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"},
            {"issue_uuid": None},
        )
        self.target.validate()
        for change in variants:
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    replace(self.target, **change).validate()

    def test_observed_linear_identity_rejects_issue_or_uuid_substitution(self):
        for change in (
            {"issue": "UIF-1633"},
            {"issue_uuid": "ffffffff-ffff-ffff-ffff-ffffffffffff"},
        ):
            with self.subTest(change=change):
                result = reconstruct(replace(self.target, **change), ScopedReader(), lambda: NOW)
                self.assertEqual(result["status"], "inconclusive")
                self.assertEqual(result["observations"], [])
                self.assertEqual(result["failed_read_kind"], "linear.issue")

    def test_legacy_unscoped_target_is_not_a_generic_cross_project_exception(self):
        Target("d" * 64, "a" * 40, "UIF-1632", TEAM, None, 1).validate()
        for change in (
            {"repository": "maldous/offmenu"},
            {"project": "offmenu"},
            {"ref": "main"},
            {"profile": "foo"},
            {"issue": "OFF-1"},
        ):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    replace(Target("d" * 64, "a" * 40, "UIF-1632", TEAM, None, 1), **change).validate()

class GenericRuntimeIsolationTests(unittest.TestCase):
    def test_active_core_has_no_retired_validator_or_literal_issue_branches(self):
        """Retired integrations remain inert unless a separate adapter owns them."""
        issue_identifier = re.compile(r"(?<![A-Za-z0-9-])[A-Z][A-Z0-9]{1,31}-[1-9][0-9]*(?![A-Za-z0-9])")
        retired = ("offmenu_native_validation", "tools.delivery.windmill")
        delivery = ROOT / "tools" / "delivery"
        publisher = delivery / "protected-publisher"
        paths = [*sorted((ROOT / "src" / "uif").rglob("*.py")),
                 delivery / "local" / "opencode",
                 delivery / "gateway" / "external_free.py", delivery / "gateway" / "quota.py",
                 publisher / "finish-document", publisher / "publish-document",
                 *sorted(p for p in publisher.glob("*.py") if not p.name.startswith("test_"))]
        for path in paths:
            with self.subTest(path=path.name):
                source = path.read_text(encoding="utf-8")
                tree = ast.parse(source, filename=str(path))
                imports = []
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        imports.extend(alias.name for alias in node.names)
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        imports.append(node.module)
                self.assertFalse(any(value.startswith(retired) for value in imports))
                # Historical descriptions can mention issues. Executable choices
                # must use current authority, never a named pilot.
                for node in ast.walk(tree):
                    if isinstance(node, (ast.If, ast.IfExp, ast.While, ast.Compare,
                                         ast.Dict, ast.Set, ast.Match)):
                        condition = getattr(node, "test", node)
                        for value in ast.walk(condition):
                            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                                self.assertIsNone(issue_identifier.search(value.value.replace("C.UTF-8", "")),
                                                  f"{path}:{value.lineno}")


if __name__ == "__main__":
    unittest.main()
