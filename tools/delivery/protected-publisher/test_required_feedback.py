import json
import os
import hashlib
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
DESCRIPTION = (
    "Fresh source-only delivery. Reverified helper `src/uif/evidence_dependencies.py` "
    "and tests `tests/delivery/test_evidence_dependencies.py`. Implement only these two paths."
)
HELPER = "src/uif/evidence_dependencies.py"
TESTS = "tests/delivery/test_evidence_dependencies.py"
REPORT = "Delivery mode: report-only\nDo not edit `src/uif/evidence_dependencies.py`."


class RequiredFeedback(unittest.TestCase):
    def setUp(self):
        self.m = runpy.run_path(str(ROOT / "finish-document"))

    def test_native_isolated_issue_root_preserves_uif_only_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)/"home"
            original="11111111-1111-4111-8111-111111111111"
            root=home/".local/share/uif/local-inference/workspaces"
            issue_root=root/"issues"/hashlib.sha256(original.encode()).hexdigest()
            work=issue_root/"worktrees/UIF-1649"
            env=dict(ITERVOX_ROUTE_KEY="uif",ITERVOX_ROUTE_TEAM_ID=self.m["UIF_TEAM"],
                     ITERVOX_ROUTE_PROJECT_ID=self.m["UIF_PROJECT"],ITERVOX_ROUTE_ISSUE_ID=original,
                     ITERVOX_ROUTE_ROOT=str(root),ITERVOX_ROUTE_ISSUE_ROOT=str(issue_root),
                     ITERVOX_ROUTE_BRANCH="feature/uif-1649-test")
            item=dict(Identifier="UIF-1649",ID=original,BranchName=env["ITERVOX_ROUTE_BRANCH"],
                      ProjectSlug="21558318e036",TeamKey="UIF",Description=REPORT)
            fn=self.m["implementation_feedback"]
            with patch.dict(os.environ,env,clear=True),patch.object(Path,"home",return_value=home), \
                 patch.object(Path,"cwd",return_value=work),patch.dict(fn.__globals__,svc=Path(tmp),read=lambda _:{"Issues":{original:item}}):
                fn()
            with patch.dict(os.environ,env,clear=True),patch.object(Path,"home",return_value=home), \
                 patch.object(Path,"cwd",return_value=root/"worktrees/UIF-1649"),patch.dict(fn.__globals__,svc=Path(tmp)),self.assertRaisesRegex(SystemExit,"worktree differs"):
                fn()
            with patch.dict(os.environ,dict(env,ITERVOX_ROUTE_PROJECT_ID="foreign"),clear=True), \
                 patch.object(Path,"home",return_value=home),patch.object(Path,"cwd",return_value=work), \
                 patch.dict(fn.__globals__,read=lambda _:self.fail("foreign project read")):
                fn()

    def test_legacy_and_explicit_scopes(self):
        scope = self.m["requested_source_paths"]
        self.assertEqual(scope(DESCRIPTION), {HELPER, TESTS})
        self.assertEqual(scope("Source-only correction: edit docs/operations/client-capabilities.md only."),
                         {"docs/operations/client-capabilities.md"})
        self.assertEqual(scope("* Change only `docs/operations/project-checks-source-branch.md`."),
                         {"docs/operations/project-checks-source-branch.md"})
        self.assertEqual(scope("The checklist in `docs/operations/business-as-usual.md` is incorrect.\n\n"
                               "Update only the existing checklist in that file."),
                         {"docs/operations/business-as-usual.md"})
        self.assertEqual(scope("Delivery mode: implementation\nRequested tracked files: "
                               f"`{HELPER}`, `{TESTS}`"), {HELPER, TESTS})
        self.assertEqual(scope("In maldous/uif on current develop update only "
                               "tests/delivery/test_publication_handoff.py. "
                               "PR #479 moved unexpected-field assertions."),
                         {"tests/delivery/test_publication_handoff.py"})
        self.assertEqual(scope("In maldous/uif develop extend tests/white_room/test_remote_evidence.py. "
                               "Exercise the explicit ProjectScope path."),
                         {"tests/white_room/test_remote_evidence.py"})
        self.assertEqual(scope("Source-only edit to `docs/project-integration.md` "
                               "in `maldous/uif` from current remote develop."),
                         {"docs/project-integration.md"})
        self.assertEqual(scope("In maldous/uif develop add a pure helper in "
                               f"{HELPER} with focused tests in {TESTS}. Resolve bounded dependencies."),
                         {HELPER, TESTS})
        self.assertIsNone(scope("Read-only investigation. In maldous/uif develop extend "
                                "tests/white_room/test_remote_evidence.py."))
        self.assertIsNone(scope("Evaluate whether to update only tests/delivery/test_publication_handoff.py."))
        self.assertIsNone(scope("Output report path: docs/report.md. Do not edit tests/source.py."))
        self.assertIsNone(scope("In other/project develop update only tests/white_room/test_remote_evidence.py."))
        self.assertIsNone(scope(REPORT))
        self.assertIsNone(scope(f"Review `{HELPER}`. Do not edit `{HELPER}`."))
        self.assertIsNone(scope("Implementation notes may mention a path but no actual requested files."))

    def test_real_immutable_git_objects(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*args):
                return subprocess.check_output(["/usr/bin/git", "-C", str(repo), *args],
                                               stderr=subprocess.DEVNULL)
            git("init", "-q", "-b", "develop")
            git("config", "user.name", "Offline Fixture")
            git("config", "user.email", "offline@example.invalid")
            for name in (HELPER, TESTS, "docs/unrelated.md"):
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("unchanged\n")
            git("add", ".")
            git("commit", "-qm", "baseline")
            git("update-ref", "refs/remotes/origin/develop", git("rev-parse", "HEAD").decode().strip())
            git("switch", "-qc", "feature/uif-1649-implementation")
            gate = self.m["require_source_delta"]
            with self.assertRaisesRegex(SystemExit, "without requested tracked source change"):
                gate(DESCRIPTION, git)
            self.assertFalse(gate(REPORT, git))
            handoff = repo / ".itervox" / "handoff"
            handoff.mkdir(parents=True)
            (handoff / "agent.md").write_text("claimed successful edits\n")
            git("add", ".itervox")
            git("commit", "-qm", "synthesized handoff only")
            with self.assertRaisesRegex(SystemExit, "without requested tracked source change"):
                gate(DESCRIPTION, git)
            (repo / "docs/unrelated.md").write_text("not requested\n")
            git("add", "docs/unrelated.md")
            git("commit", "-qm", "unrelated change")
            with self.assertRaisesRegex(SystemExit, "without requested tracked source change"):
                gate(DESCRIPTION, git)
            (repo / HELPER).write_text("actual implementation\n")
            git("add", HELPER)
            git("commit", "-qm", "source change")
            self.assertTrue(gate(DESCRIPTION, git))
            self.assertFalse(gate(REPORT, git))

    def test_current_native_issue_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            work = home / ".local/share/uif/local-inference/workspaces/worktrees/UIF-1649"
            work.mkdir(parents=True)
            def git(*args):
                return subprocess.check_output(["/usr/bin/git", "-C", str(work), *args],
                                               stderr=subprocess.DEVNULL)
            git("init", "-q", "-b", "develop")
            git("config", "user.name", "Offline Fixture")
            git("config", "user.email", "offline@example.invalid")
            path = work / HELPER
            path.parent.mkdir(parents=True)
            path.write_text("pass\n")
            git("add", ".")
            git("commit", "-qm", "baseline")
            git("update-ref", "refs/remotes/origin/develop", git("rev-parse", "HEAD").decode().strip())
            branch = "feature/uif-1649-repair"
            git("switch", "-qc", branch)
            item = {"Identifier": "UIF-1649", "TeamKey": "UIF", "ProjectSlug": "21558318e036",
                    "Title": "Implementation", "Description": DESCRIPTION, "BranchName": branch}
            store = Mock(return_value={"Issues": {"fixture": item}})
            session = {"owner": "itervox", "identifier": "UIF-1649", "status": "running",
                       "title": "Implementation", "runId": "run-012abc"}
            operator = Mock(return_value={"sessions": [session]})
            with patch.object(Path, "home", return_value=home), patch.object(Path, "cwd", return_value=work), \
                    patch.dict(self.m["implementation_feedback"].__globals__, read=store, operator=operator):
                with self.assertRaisesRegex(SystemExit, "without requested tracked source change"):
                    self.m["implementation_feedback"]()
                session["kind"] = "reviewer"
                self.m["implementation_feedback"]()  # reviewer is not an implementation worker
                session.pop("kind")
                operator.side_effect = OSError("temporary read error")
                with patch.object(self.m["implementation_feedback"].__globals__["time"], "sleep"):
                    with self.assertRaisesRegex(SystemExit, "scope could not be verified"):
                        self.m["implementation_feedback"]()
                operator.side_effect = None
                session["title"] = "Changed title"
                with patch.object(self.m["implementation_feedback"].__globals__["time"], "sleep"):
                    with self.assertRaisesRegex(SystemExit, "scope could not be verified"):
                        self.m["implementation_feedback"]()
                session["title"] = "Implementation"
                operator.side_effect = [OSError("temporary read error"), {"sessions": [session]}]
                with patch.object(self.m["implementation_feedback"].__globals__["time"], "sleep"):
                    with self.assertRaisesRegex(SystemExit, "without requested tracked source change"):
                        self.m["implementation_feedback"]()
                operator.side_effect = None
                item["Description"] = REPORT
                self.m["implementation_feedback"]()
                item["Description"] = DESCRIPTION
                path.write_text("actual source change\n")
                git("add", HELPER)
                git("commit", "-qm", "source")
                self.m["implementation_feedback"]()

    def test_required_cli_preserves_best_effort_feedback(self):
        gate = Mock()
        old = Mock(return_value=Mock(returncode=1))
        with patch.dict(self.m["required_feedback"].__globals__,
                        implementation_feedback=gate), patch.object(subprocess, "run", old):
            self.m["cli"](["--required-feedback"])
        gate.assert_called_once_with()
        old.assert_called_once()
        self.assertIn("--feedback", old.call_args.args[0])
        gate = Mock(side_effect=SystemExit("implementation completed without requested tracked source change"))
        old.reset_mock()
        with patch.dict(self.m["required_feedback"].__globals__,
                        implementation_feedback=gate), patch.object(subprocess, "run", old):
            with self.assertRaisesRegex(SystemExit, "without requested tracked source change"):
                self.m["cli"](["--required-feedback"])
        old.assert_not_called()

if __name__ == "__main__":
    unittest.main()
