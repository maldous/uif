import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlunsplit

from uif.engine import Hold
from uif.scope import _scope, contract, production_scope_requested, request_hold


def issue_url(slug):
    key = f"EXAMPLE-{42}"
    return urlunsplit(("https", "linear.app", f"/workspace/issue/{key}/{slug}", "", ""))


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory()))
        self.files = [
            "README.md",
            "src/uif/engine.py",
            "docs/agents/startup-template.md",
        ]
        (self.work / "docs").mkdir()

    def test_tentative_question_and_conflicting_runtime_outcomes_hold(self):
        self.assertTrue(request_hold("Should we update README.md?"))
        for requirement in ("No installation is required", "Do not deploy to production"):
            with self.subTest(requirement=requirement):
                documentation = "Edit README.md.\n\n" + requirement + "."
                self.assertFalse(request_hold(documentation))
                self.assertEqual(contract(documentation, ["README.md"]), "source")
                runtime = "Edit src/uif/engine.py.\n\n" + requirement + "."
                self.assertTrue(request_hold(runtime))
                self.assertEqual(contract(runtime, ["src/uif/engine.py"]), "mixed")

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

    def test_template_dependency_prompt_cannot_impose_or_lift_a_hold(self):
        prompt = "Record any permissions, operational holds or pending operations."
        text = "Clarify recovery instructions in README.md.\n\n## Dependencies and holds\n\n" + prompt
        self.assertFalse(request_hold(text))
        self.assertEqual(contract(text, ["README.md"]), "source")
        for condition in ("Pending approval", "Permission required before delivery",
                          "On hold", "Do not merge", "Deploy to staging"):
            with self.subTest(condition=condition):
                self.assertTrue(request_hold(text + " " + condition))
                self.assertTrue(request_hold(condition + ". " + text))
        self.assertTrue(request_hold(text[:-1] + " until approved."))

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

    def test_markdown_file_lists_bind_scope_and_required_edits(self):
        task = "Update command documentation\n\nFiles:\n- README.md"
        self.assertFalse(request_hold(task))
        self.assertEqual(_scope(self.work, self.files, task), {"README.md"})
        self.assertEqual(contract(task, []), "incomplete")
        self.assertEqual(contract(task, ["README.md"]), "source")

        task = "## Requested files:\n1. `README.md`\n2. `docs.example.md`"
        files = ["README.md", "docs.example.md"]
        self.assertFalse(request_hold(task))
        self.assertEqual(_scope(self.work, files, task), set(files))
        self.assertEqual(contract(task, ["README.md"]), "incomplete")
        self.assertEqual(contract(task, files), "source")

    def test_invalid_markdown_file_lists_preserve_holds(self):
        for task in (
            "Files:",
            "Files:\n- TBD",
            "Files:\n- README.md\n- TBD",
            "Files:\n- README.md\n- ../outside.md",
            "Files:\n- README.md\n- src/uif/credentials.py",
            "Only edit README.md.\n\nFiles:\n- src/uif/engine.py",
            "Update details.\n\n```markdown\nFiles:\n- README.md\n```",
            "Update details.\n\n    Files:\n    - README.md",
        ):
            with self.subTest(task=task):
                self.assertTrue(request_hold(task))
                with self.assertRaises(Hold):
                    _scope(self.work, self.files, task)
        self.assertTrue(request_hold("Files:\n- README.md\n- Hold: README.md"))

    def test_native_linear_reference_preserves_repository_scope(self):
        link = f"[earlier issue]({issue_url('deploy-example')})"
        task = f"Only update README.md.\n\nReference: {link}."
        self.assertFalse(request_hold(task))
        self.assertEqual(_scope(self.work, self.files, task), {"README.md"})
        self.assertEqual(contract(task, ["README.md"]), "source")
        self.assertEqual(contract(task, []), "incomplete")
        self.assertTrue(request_hold(task + " Hold until approved."))
        self.assertTrue(request_hold(f"Only update README.md. Send the result to {link}."))
        self.assertTrue(request_hold(task.replace("earlier issue", "src/uif/engine.py")))
        self.assertTrue(request_hold(task.replace("linear.app/", "linear.app.example/")))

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
            "Do not deploy to production.",
            "Acceptance: Verify the example runs in tests.",
            "Verification: Confirm that the command works under offline tests.",
        ):
            text = f"Update README.md. {clause}"
            with self.subTest(clause=clause):
                self.assertFalse(request_hold(text))
                self.assertEqual(contract(text, ["README.md"]), "source")
        self.assertFalse(request_hold("Update README.md only if tests pass."))

    def test_production_detection_preserves_unqualified_mentions(self):
        for text in (
            "Update README.md. Do not deploy to production.",
            "Update README.md.\n\n- Don't deploy to production.",
        ):
            with self.subTest(text=text):
                self.assertFalse(production_scope_requested(text))
        for text in (
            "Update production guidance. Do not deploy to production.",
            "Do not deploy to production until approved.",
            "Required installation in production.",
            f"Reference: [prior work]({issue_url('production')})",
        ):
            with self.subTest(text=text):
                self.assertTrue(production_scope_requested(text))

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
            "Acceptance: Verify the example runs in the live service.",
            "Acceptance: Verify the example runs in tests, then deploy it.",
            "At the end, attach a screenshot to this Linear issue.",
            "Push to main.",
            "Merge to main.",
        ):
            text = f"Update README.md. {clause}"
            with self.subTest(clause=clause):
                self.assertTrue(request_hold(text))
                self.assertEqual(contract(text, ["README.md"]), "external")

    def test_premerge_review_requested_by_issue_creator_holds(self):
        task = "Update README.md. Let me look at the diff before it lands."
        self.assertTrue(request_hold(task))

    def test_mixed_destinations_require_separate_acceptance(self):
        text = "Edit src/uif/engine.py and docs/agents/startup-template.md."
        self.assertTrue(request_hold(text))
        paths = ["src/uif/engine.py", "docs/agents/startup-template.md"]
        self.assertEqual(
            contract("Improve recovery guidance and behavior.", paths), "mixed"
        )
