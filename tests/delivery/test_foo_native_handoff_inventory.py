"""Keep the offline handoff evidence map linked to existing executable checks."""
import ast
import json
from pathlib import Path
import re
from unittest import TestCase

HERE = Path(__file__).resolve().parent
INVENTORY = HERE.parents[1] / "docs/operations/native-handoff-coverage.json"


class NativeHandoffCoverageTests(TestCase):
    def test_scope_and_edges_are_explicit_and_have_unique_owners_and_recovery_records(self):
        data = json.loads(INVENTORY.read_text())
        self.assertEqual(data["schema"], "uif.foo-native-handoff-coverage/1")
        self.assertIn("not live acceptance", data["scope"])
        self.assertEqual(sorted(r["edge"] for r in data["transitions"]), sorted({
            "source-to-plan", "plan-to-admission", "admission-to-assess", "assess-to-author",
            "author-to-review", "author-stopped-to-disposition", "review-to-publish",
            "publish-to-deployment", "deployment-to-terminal", "terminal-to-release-and-refill",
            "terminal-to-linear-done", "release-to-cutover-or-rollback",
        }))
        for row in data["transitions"]:
            with self.subTest(edge=row["edge"]):
                for field in ("owner", "receipt", "recover"):
                    self.assertTrue(isinstance(row[field], str) and row[field].strip())
                self.assertEqual(set(row["checks"]), {"exact", "failure"})
                self.assertNotEqual(row["checks"]["exact"], row["checks"]["failure"])

    def test_interruption_contexts_have_distinct_named_checks(self):
        contexts = json.loads(INVENTORY.read_text())["contexts"]
        self.assertEqual(len(contexts), len({r["context"] for r in contexts}))
        for row in contexts:
            self.assertTrue(row["context"] and row["expected"])
            self._verify_reference(row["check"])

    def test_every_reference_selects_a_real_test(self):
        for row in json.loads(INVENTORY.read_text())["transitions"]:
            for kind, ref in row["checks"].items():
                with self.subTest(edge=row["edge"], case=kind):
                    self._verify_reference(ref)

    def _verify_reference(self, ref):
        self.assertRegex(ref["module"], r"^test_[a-z0-9_]+$")
        self.assertTrue(re.fullmatch(r"test_[a-z0-9_]+", ref["test"]))
        path = HERE / (ref["module"] + ".py")
        functions = [node for node in ast.walk(ast.parse(path.read_text()))
                     if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
        self.assertEqual(sum(x.name == ref["test"] for x in functions), 1)
