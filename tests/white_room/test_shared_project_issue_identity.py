"""Regression coverage for generic project/issue identity admission."""
import ast
import copy
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import re
import sys
import unittest
from uuid import uuid4


if __package__:
    from .fixture_identities import BLOCKER_KEY, CROSS_TEAM_KEY, MAIN_KEY, OTHER_REPOSITORY, REPOSITORY
else:
    from fixture_identities import BLOCKER_KEY, CROSS_TEAM_KEY, MAIN_KEY, OTHER_REPOSITORY, REPOSITORY


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "white_room"))
from remote_evidence import ProjectScope, Target, reconstruct


TEAM = str(uuid4())
WORKSPACE = str(uuid4())
PROJECT = str(uuid4())
ISSUE_UUID = str(uuid4())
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
                "base": {"repo": {"full_name": REPOSITORY}, "ref": "develop", "sha": "b" * 40},
                "head": {"sha": commit},
            },
            "github.compare": {
                "status": "identical", "base_commit": {"sha": commit},
                "merge_base_commit": {"sha": commit}, "commits": [],
            },
            "linear.issue": {
                "id": MAIN_KEY, "uuid": ISSUE_UUID, "workspaceId": WORKSPACE,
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
            REPOSITORY, "develop", "uif", "cloud", WORKSPACE, TEAM,
            PROJECT,
        )
        self.target = Target(
            "d" * 64, "a" * 40, MAIN_KEY, TEAM, PROJECT, 1,
            REPOSITORY, "develop", "uif", "cloud", self.scope, ISSUE_UUID,
        )

    def test_explicit_scope_rejects_each_cross_project_or_issue_substitution(self):
        variants = (
            {"repository": OTHER_REPOSITORY},
            {"ref": "main"},
            {"project": "other"},
            {"profile": "foo"},
            {"linear_team_id": str(uuid4())},
            {"linear_project_id": str(uuid4())},
            {"issue_uuid": None},
        )
        self.target.validate()
        for change in variants:
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    replace(self.target, **change).validate()

    def test_observed_linear_identity_rejects_issue_or_uuid_substitution(self):
        for change in (
            {"issue": BLOCKER_KEY},
            {"issue_uuid": str(uuid4())},
        ):
            with self.subTest(change=change):
                result = reconstruct(replace(self.target, **change), ScopedReader(), lambda: NOW)
                self.assertEqual(result["status"], "inconclusive")
                self.assertEqual(result["observations"], [])
                self.assertEqual(result["failed_read_kind"], "linear.issue")

    def test_unscoped_target_is_refused_before_read(self):
        reader = ScopedReader()
        reader.responses.clear()
        with self.assertRaisesRegex(ValueError, 'reviewed scope required'):
            reconstruct(replace(self.target, scope=None), reader, lambda: NOW)

    def test_independent_enrollment_with_reused_display_key(self):
        reader = ScopedReader()
        workspace, team, project, issue = (str(uuid4()) for _ in range(4))
        scope = ProjectScope(OTHER_REPOSITORY, 'develop', 'other', 'cloud', workspace, team, project)
        target = replace(self.target, scope=scope, repository=OTHER_REPOSITORY, project='other',
                         linear_team_id=team, linear_project_id=project, issue_uuid=issue)
        reader.responses['github.pr']['base']['repo']['full_name'] = OTHER_REPOSITORY
        reader.responses['linear.issue'].update(workspaceId=workspace, teamId=team, projectId=project, uuid=issue)
        original = reconstruct(self.target, ScopedReader(), lambda: NOW)
        alternate = reconstruct(target, reader, lambda: NOW)
        self.assertEqual(original['status'], 'observed')
        self.assertEqual(alternate['status'], 'observed')
        self.assertEqual(original['work']['id'], alternate['work']['id'])
        self.assertNotEqual(original['work']['uuid'], alternate['work']['uuid'])
        reader.responses['linear.issue']['id'] = CROSS_TEAM_KEY
        alternate_key = reconstruct(replace(target, issue=CROSS_TEAM_KEY), reader, lambda: NOW)
        self.assertEqual(alternate_key['status'], 'observed')
        reader.responses['linear.issue']['id'] = target.issue
        reader.responses['linear.issue']['workspaceId'] = self.scope.workspace_id
        self.assertEqual(reconstruct(target, reader, lambda: NOW)['status'], 'inconclusive')


class GenericRuntimeIsolationTests(unittest.TestCase):
    def test_active_core_has_no_delivery_tool_imports_or_literal_issue_branches(self):
        """Keep the core independent of standalone delivery and project-specific validators."""
        issue_identifier = re.compile(r"(?<![A-Za-z0-9-])[A-Z][A-Z0-9]{1,31}-[1-9][0-9]*(?![A-Za-z0-9])")
        standalone = ("offmenu_native_validation", "tools.delivery")
        paths = sorted((ROOT / "src" / "uif").rglob("*.py"))
        paths.extend(sorted((ROOT / "tools" / "white_room").rglob("*.py")))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(path=path.name):
                source = path.read_text(encoding="utf-8")
                tree = ast.parse(source, filename=str(path))
                imports = []
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        imports.extend(alias.name for alias in node.names)
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        imports.extend(f"{node.module}.{alias.name}" for alias in node.names)
                self.assertFalse(any(value.startswith(standalone) for value in imports))
                # Runtime choices must use the supplied enrollment.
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
