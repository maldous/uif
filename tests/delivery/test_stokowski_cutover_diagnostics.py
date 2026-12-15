"""The held installer retains the shared diagnostic observer contract."""
import ast
from pathlib import Path
import unittest

from uif import stokowski_foo_held_installer as subject


class CutoverDiagnosticsTests(unittest.TestCase):
    def test_actual_installer_wrappers_share_observer_and_include_resume(self):
        tree = ast.parse(Path(subject.__file__).read_text())
        bindings = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name) and node.func.id == "CoupledHeldInstaller"]
        self.assertEqual(len(bindings), 1)
        stages = []
        for node in bindings[0].args:
            call = node.body if isinstance(node, ast.Lambda) else None
            self.assertIsInstance(call, ast.Call)
            self.assertEqual(getattr(call.func, "id", None), "observe")
            stages.append(call.args[0].value)
        self.assertEqual(stages, ["preflight", "apply", "reconcile_apply", "rollback",
                                  "reconcile_rollback", "resume", "reconcile_resume"])

    def test_shared_diagnostic_contract_is_retained(self):
        source = Path(subject.__file__).read_text()
        self.assertIn("from .stokowski_diagnostics import record_diagnostic", source)
        self.assertIn('record_diagnostic("installer", stage, "hold", reason, started,', source)
        self.assertIn('record_diagnostic("installer", stage, "verified", "held_state_verified", started,', source)
        self.assertNotIn("repair-resume-send", source)


if __name__ == "__main__":
    unittest.main()
