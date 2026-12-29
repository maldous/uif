import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from uif.engine import Hold
from uif.scope import _scope, contract, request_hold


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory()))
        self.files = [
            "README.md",
            "src/uif/engine.py",
            "docs/agents/startup-template.md",
        ]
        (self.work / "docs").mkdir()

    def test_narrow_file_directives(self):
        for text in (
            "Update README.md without modifying any other files.",
            "Update README.md. Do not edit any other files.",
            "Only edit the readme. Do not edit any other files.",
            "Update README.md. Make no other changes.",
        ):
            with self.subTest(text=text):
                self.assertFalse(request_hold(text))
                self.assertEqual(_scope(self.work, self.files, text), {"README.md"})

    def test_reference_and_exclusion_never_grant_edit_authority(self):
        for text in (
            "Only edit README.md. Leave src/uif/engine.py untouched.",
            "Only edit README.md. See src/uif/engine.py for details.",
            "Only edit README.md. For reference see src/uif/engine.py.",
            "Update README.md without changing src/uif/engine.py.",
            "Do not modify any other files.",
            "Only edit the documentation.",
            "Leave src/uif/engine.py untouched.",
        ):
            with self.subTest(text=text):
                self.assertTrue(request_hold(text))
                with self.assertRaises(Hold):
                    _scope(self.work, self.files, text)

    def test_creation_applies_only_to_its_named_targets(self):
        with self.assertRaises(Hold):
            _scope(self.work, self.files, "Update docs/old.md and create docs/new.md.")
        self.assertEqual(
            _scope(self.work, self.files, "Update README.md and create docs/new.md."),
            {"README.md", "docs/new.md"},
        )

    def test_approval_and_remote_restrictions(self):
        for text in (
            "Update README.md locally. Do not open a PR.",
            "Update README.md locally. No remote changes.",
            "Update README.md. Branch only. No pull request.",
            "Update README.md. PR only. No merging.",
            "Update README.md. Leave as a draft PR.",
            "Approval is required before proceeding.",
            "Publication requires my approval.",
            "Only proceed after legal review.",
            "Update README.md only when I give the green light.",
            "Update README.md only after\nI approve.",
            "After my approval, merge.",
        ):
            with self.subTest(text=text):
                self.assertTrue(request_hold(text))

    def test_routine_requirements_do_not_imply_other_destinations(self):
        for clause in (
            "Merge only after CI passes.",
            "No deployment required.",
            "No installation is necessary.",
        ):
            text = f"Update README.md. {clause}"
            with self.subTest(clause=clause):
                self.assertFalse(request_hold(text))
                self.assertEqual(contract(text, ["README.md"]), "source")
        self.assertFalse(request_hold("Update README.md only if tests pass."))

    def test_external_targets_never_use_source_contract(self):
        for clause in (
            "Installation on Foo is required.",
            "Installation is required on Foo.",
            "Installation is mandatory.",
            "Requires installation on Foo.",
            "Push to main.",
            "Merge to main.",
        ):
            text = f"Update README.md. {clause}"
            with self.subTest(clause=clause):
                self.assertTrue(request_hold(text))
                self.assertEqual(contract(text, ["README.md"]), "external")

    def test_mixed_destinations_require_separate_acceptance(self):
        text = "Edit src/uif/engine.py and docs/agents/startup-template.md."
        self.assertTrue(request_hold(text))
        paths = ["src/uif/engine.py", "docs/agents/startup-template.md"]
        self.assertEqual(
            contract("Improve recovery guidance and behavior.", paths), "mixed"
        )
