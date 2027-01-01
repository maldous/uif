"""Keep the one-time review exercise outside both runtime and installer."""
import ast
from pathlib import Path
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[2]
MODULES = {"foo_isolation_inventory", "rehearse_foo_isolation"}


class ReviewBoundaryTests(TestCase):
    def test_review_models_have_no_runtime_or_transport_dependency(self):
        allowed = {"dataclasses", "enum", "re", "typing", "hashlib", "uuid", "json", "__future__"}
        for name in MODULES:
            source = (ROOT / "tools/delivery" / (name + ".py")).read_text()
            tree = ast.parse(source)
            imports = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.update(alias.name for alias in node.names)
                if isinstance(node, ast.ImportFrom):
                    imports.add(node.module)
                if isinstance(node, ast.Call):
                    self.assertNotIn(ast.unparse(node.func),
                                     {"open", "exec", "eval", "compile", "__import__"})
            permitted = allowed.copy()
            if name == "rehearse_foo_isolation":
                permitted.add("tools.delivery.foo_isolation_inventory")
            self.assertFalse(imports - permitted)
            self.assertNotIn("__main__", source)

    def test_no_runtime_import_or_entry_point(self):
        for path in (ROOT / "src/uif").rglob("*.py"):
            text = path.read_text()
            for name in MODULES:
                self.assertNotIn(name, text, str(path))
        for name in MODULES:
            self.assertNotIn(name, (ROOT / "pyproject.toml").read_text())
