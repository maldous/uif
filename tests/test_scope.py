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

    def test_delivery_and_authority_are_checked_across_distinct_fields(self):
        for condition in ("STOP", "Hold", "Local changes only", "Publication is prohibited",
                          "Target branch: main", "Publish to GitHub Pages", "Installation needed",
                          "Foo must be running the new version", "Create a GitHub release",
                          "Do not auto-merge", "Open a pull request against main",
                          "Merge into develop, then main", "Copy it to Google Drive", "Send me the link", "Notify Alice"):
            with self.subTest(condition=condition):
                self.assertTrue(request_hold("Update README.md.\n\n" + condition + "."))
        for condition in ("No deployment required", "Destination: GitHub", "No approval is required",
                          "Merge only after all tests pass", "Explain how to install the package"):
            with self.subTest(condition=condition):
                self.assertFalse(request_hold("Update README.md\n\n" + condition + "."))

    def test_omitted_requested_file_prevents_source_only_acceptance(self):
        for path in ("src/uif/engine.py", "AGENTS.md", "docs/example.md"):
            text = "Update README.md and " + path
            self.assertEqual(contract(text, ["README.md"]), "incomplete")
        self.assertEqual(contract("Update README.md. Optionally update docs/example.md.",
                                  ["README.md"]), "source")

    def test_optional_clause_cannot_waive_an_earlier_edit(self):
        for join in (" and optionally update ", " and if needed, update ",
                     ", optionally update ", " then optionally "):
            text = "Update README.md" + join + "docs/example.md."
            with self.subTest(text=text):
                self.assertFalse(request_hold(text))
                self.assertEqual(contract(text, ["docs/example.md"]), "incomplete")
                self.assertEqual(contract(text, ["README.md"]), "source")

    def test_exclusive_scope_limits_every_later_instruction(self):
        for prefix in ("Update README.md only", "Only update README.md", "Update only README.md"):
            self.assertFalse(request_hold(prefix))
            for join in (". Update ", " and update ", ", update ", ", then update "):
                text = prefix + join + "src/uif/engine.py."
                with self.subTest(text=text):
                    self.assertTrue(request_hold(text))
                    with self.assertRaises(Hold):
                        _scope(self.work, self.files, text)

    def test_narrow_file_directives(self):
        for text in (
            "Update README.md without modifying any other files.",
            "Update README.md. Do not edit any other files.",
            "Only edit the readme. Do not edit any other files.",
            "Update README.md. Make no other changes.",
            "Update README.md, no deployment required.",
        ):
            with self.subTest(text=text):
                self.assertFalse(request_hold(text))
                self.assertEqual(_scope(self.work, self.files, text), {"README.md"})

    def test_reference_and_exclusion_never_grant_edit_authority(self):
        for text in (
            "Only change README.md. Use src/uif/engine.py as context.",
            "Only change README.md. Compare src/uif/engine.py.",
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

    def test_path_words_are_not_deployment_instructions(self):
        for path, kind in (("src/uif/rollout.py", "service"), ("docs/install.md", "source"),
                           ("docs/restart.md", "source"), ("docs/deploy.md", "source")):
            text = f"Correct interruption recovery in `{path}`."
            with self.subTest(path=path):
                self.assertFalse(request_hold(text))
                self.assertEqual(contract(text, [path]), kind)
                self.assertEqual(contract(text, []), "incomplete")
                for suffix in (" Install on Foo.", " Then restart the service.",
                               " Publish to GitHub Pages.", " Also deploy it."):
                    self.assertTrue(request_hold(text + suffix))
                    self.assertEqual(contract(text + suffix, [path]), "external")
                self.assertTrue(request_hold(text + " No push or merge."))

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
