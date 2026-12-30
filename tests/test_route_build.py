"""Offline source route qualification with disposable Git fixtures."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from uif.build import (
    Build, _NODE_REPORTER, check_inputs, git, validate_paths, validate_qualification, verify_route_inputs,
)
from uif.engine import Hold, digest
from uif.scope import request_hold
from uif.worker import safe_path


class RouteBuildTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / "source"
        self.source.mkdir()
        git(self.source, "init", "-b", "develop")
        for filename in (
            "README.md",
            "docs/note.md",
            "docs_extra/hidden.md",
            "AGENTS.md",
            "src/uif/engine.py",
            "tests/check.py",
            "tests/support.py",
            "tests/readme.test.mjs",
            "package.json",
        ):
            path = self.source / filename
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text("original\n")
        git(self.source, "add", ".")
        git(self.source, "commit", "-m", "fixture")
        self.journal = Mock(root=self.root)
        self.publisher = Mock()
        self.publisher.policy.repository = "synthetic-owner/fixture"
        self.publisher.policy.base_branch = "develop"
        self.publisher.base_tip.return_value = git(self.source, "rev-parse", "HEAD")
        self.provider = Mock()
        self.provider.return_value.ask.side_effect = [
            {"edits": [{"path": "README.md", "old": "original", "new": "corrected"}]},
            {"findings": []},
        ]
        self.operation = dict(op=str(uuid4()), attempt=1)
        self.qualification = [["python3", "tests/check.py"]]
        self.inputs = check_inputs(self.source, self.qualification)
        self.paths = ["README.md", "docs/"]

    def clone_local(self, root, *args):
        if args[0] == "clone":
            return git(root, "clone", "--no-local", "--", str(self.source), ".")
        return git(root, *args)

    def build(self, **options):
        return Build(
            self.journal,
            self.publisher,
            self.provider,
            **{"qualification": self.qualification, "paths": self.paths, "inputs": self.inputs, **options},
        )

    def checkout(self):
        self.enterContext(patch("uif.build.git", side_effect=self.clone_local))
        self.enterContext(patch("uif.build.resources"))
        return self.enterContext(patch("uif.build.sandbox", return_value=True))

    def test_pre_enrollment_checks_pinned_tree_without_running_it(self):
        def clone(root, *args):
            if args[0] == "clone":
                self.assertIn("--no-checkout", args)
                return git(root, *args[:-2], self.source.as_uri(), ".")
            self.assertFalse((root / "tests").exists())
            return git(root, *args)

        route = {"qualification": self.qualification, "check_inputs": self.inputs}
        with patch("uif.build.git", side_effect=clone), patch("uif.build.resources"), \
                patch("uif.build.sandbox", side_effect=AssertionError("unexpected execution")):
            tip = self.publisher.base_tip.return_value
            self.assertEqual(verify_route_inputs(route, self.publisher), tip)
            self.publisher.verify_project_workflows.assert_called_once_with(tip)
            with self.assertRaises(Hold):
                verify_route_inputs(dict(route, check_inputs="0" * 64), self.publisher)
            with self.assertRaises(Hold):
                verify_route_inputs(dict(route, qualification=[["python3", "tests/check-missing.py"]]),
                                    self.publisher)
            self.publisher.base_tip.side_effect = [tip, "a" * 40]
            with self.assertRaises(Hold):
                verify_route_inputs(route, self.publisher)
        self.provider.assert_not_called()

    def test_configuration_accepts_only_fixed_commands_and_narrow_paths(self):
        node = ["node", "--test", "checks/readme.test.mjs"]
        self.assertEqual(validate_qualification([node]), [node])
        cloud = ["python3", "scripts/check-export.py"]
        self.assertEqual(validate_qualification([cloud]), [cloud])
        validated = validate_qualification(self.qualification)
        self.qualification[0][1] = "tests/changed.py"
        self.assertEqual(validated, [["python3", "tests/check.py"]])
        for invalid in (
            None,
            [],
            "python3 tests/check.py",
            [["true"]],
            [["python3", "-c", "pass"]],
            [["python3", "-m", "unittest"]],
            [["bash", "tests/check.py"]],
            [["/usr/bin/python3", "tests/check.py"]],
            [["python3", "-I", "tests/check.py"]],
            [["python3", "src/check.py"]],
            [["python3", "scripts/deploy.py"]],
            [["python3", "tests/test_definitions.py"]],
            [["python3", "tests/__init__.py"]],
            [["python3", "tests/../check.py"]],
            [["python3", "/tests/check.py"]],
            [["python3", "tests//check.py"]],
            [["python3", "tests/check.py;echo"]],
            [["python3", "tests/check.py\n"]],
            [["python3", 7]],
            [["node", "--test", "tests/readme.mjs"]],
            [["node", "--test"]],
            [node, node],
            [node] * 9,
        ):
            with self.subTest(configuration=invalid), self.assertRaises(ValueError):
                validate_qualification(invalid)
        self.assertEqual(validate_paths(self.paths), self.paths)
        self.assertIsNot(validate_paths(self.paths), self.paths)
        for invalid in (
            [],
            None,
            "docs/",
            ["/"],
            ["."],
            [".."],
            ["../"],
            ["/docs/"],
            ["docs/../notes/"],
            ["docs//"],
            ["docs/*"],
            ["docs\\notes/"],
            ["docs/README.md\n"],
            ["docs/README.md", "docs/README.md"],
            ["secrets/"],
            ["README.md", 1],
        ):
            with self.subTest(paths=invalid), self.assertRaises(ValueError):
                validate_paths(invalid)
        with self.assertRaises(ValueError):
            self.build(paths=None)
        with self.assertRaises(ValueError):
            self.build(qualification=None)

    def test_explicit_outside_and_non_source_requests_stop_before_checkout_or_model(
        self,
    ):
        build = self.build(
            paths=self.paths + ["tests/", "src/", "AGENTS.md", "package.json"],
        )
        for text in (
            "Update README.md and docs_extra/hidden.md.",
            "Update README.md and optionally docs_extra/hidden.md.",
            "Edit tests/check.py.",
            "Edit tests/support.py.",
            "Edit package.json.",
            "Edit src/uif/engine.py.",
            "Edit AGENTS.md.",
            "Edit README.md and install on Foo.",
            "Edit README.md and verify production.",
        ):
            with (
                self.subTest(text=text),
                patch("uif.build.resources") as prepare,
                patch("uif.build.git") as transport,
                self.assertRaises(Hold),
            ):
                build(self.operation, text)
            prepare.assert_not_called()
            transport.assert_not_called()
        self.publisher.base_tip.assert_not_called()
        self.provider.assert_not_called()

    def test_implicit_disclosure_scope_and_checks_are_bound_to_the_candidate(self):
        sandbox = self.checkout()
        node = ["node", "--test", "tests/readme.test.mjs"]
        qualification = self.qualification + [node]
        build = self.build(qualification=qualification, paths=self.paths + ["tests/"])
        with patch("uif.build.os.access", return_value=True):
            result = build(self.operation, "Correct the spelling in the documentation")
        work = Path(result["checkout"])
        tree = git(work, "rev-parse", "HEAD^{tree}")
        self.assertEqual(result["contract"], "source")
        self.assertEqual(result["paths"], ["README.md"])
        self.assertEqual(
            result["qualification"], dict(tree=tree, profile=build.profile)
        )
        self.assertEqual(build.profile, digest([qualification, self.paths + ["tests/"], self.inputs]))
        self.assertEqual(result["target"]["candidate_tree"], tree)
        self.assertEqual(
            set(self.provider.return_value.ask.call_args_list[0].args[2]["files"]),
            {"README.md", "docs/note.md"},
        )
        self.assertEqual(
            [call.args for call in sandbox.call_args_list],
            [
                (work, "/usr/bin/python3", "-E", "-S", "-B", "tests/check.py"),
                (work, "/usr/bin/node", "--test", _NODE_REPORTER, "--", "tests/readme.test.mjs"),
            ],
        )
        checks = [
            call.kwargs
            for call in self.journal.event.call_args_list
            if call.kwargs["stage"] == "route_check"
        ]
        self.assertEqual(
            checks,
            [
                dict(
                    stage="route_check",
                    tree=tree,
                    profile=build.profile,
                    check=index,
                    outcome="verified",
                )
                for index in (1, 2)
            ],
        )
        self.assertTrue(
            build.cleared_review(
                self.operation, "Correct the spelling in the documentation"
            )
        )
        self.assertFalse(
            self.build().cleared_review(
                self.operation,
                "Correct the spelling in the documentation",
            )
        )
        self.assertFalse(
            self.build(qualification=qualification).cleared_review(
                self.operation,
                "Correct the spelling in the documentation",
            )
        )
        self.assertEqual((self.source / "README.md").read_text(), "original\n")

    def test_routed_files_retain_public_scope_and_default_extension_boundaries(self):
        for suffix in ("go", "js", "jsx", "ts", "tsx", "mjs", "rs", "html", "css"):
            path = "src/public/deploy." + suffix
            with self.subTest(path=path):
                self.assertFalse(safe_path(path))
                self.assertTrue(safe_path(path, routed=True))
                self.assertTrue(request_hold("Correct " + path))
                self.assertFalse(request_hold("Correct " + path, routed=True))
                self.assertTrue(request_hold("Correct " + path + " and deploy it", routed=True))
        for path in ("proof.lean", ".github/workflows/check.yml", "src/private/a.ts", "../src/a.go"):
            with self.subTest(path=path):
                self.assertFalse(safe_path(path, routed=True))
                self.assertTrue(request_hold("Correct " + path, routed=True))

    def test_routed_product_change_uses_only_permitted_files_and_the_reviewed_harness(self):
        path = "src/format.ts"
        (self.source / path).write_text("export const span = 1\n")
        git(self.source, "add", ".")
        git(self.source, "commit", "-m", "product source only")
        self.publisher.base_tip.return_value = git(self.source, "rev-parse", "HEAD")
        self.provider.return_value.ask.side_effect = [
            {"edits": [{"path": path, "old": "span = 1", "new": "span = 2"}]},
            {"findings": []},
        ]
        sandbox = self.checkout()
        result = self.build(paths=[path])(self.operation, "Correct span in " + path + ".")
        self.assertEqual(result["paths"], [path])
        self.assertEqual(result["contract"], "source")
        self.assertEqual(set(self.provider.return_value.ask.call_args_list[0].args[2]["files"]), {path})
        self.assertIn("span = 2", (Path(result["checkout"]) / path).read_text())
        sandbox.assert_called_once()

    def test_harness_drift_on_an_advancing_base_prevents_inference(self):
        sandbox = self.checkout()
        for file in ("tests/support.py", "package.json"):
            (self.source / file).write_text("replacement\n")
            git(self.source, "add", ".")
            git(self.source, "commit", "-m", "changed inputs")
            self.publisher.base_tip.return_value = git(self.source, "rev-parse", "HEAD")
            with self.subTest(file=file), self.assertRaises(Hold):
                self.build()(dict(op=str(uuid4()), attempt=1), "Update README.md.")
            self.inputs = check_inputs(self.source, self.qualification)
        sandbox.assert_not_called()
        self.provider.assert_not_called()

    def test_missing_empty_or_symlinked_harness_holds_before_inference(self):
        sandbox = self.checkout()
        with self.assertRaises(Hold):
            self.build(qualification=[["python3", "checks/check_missing.py"]])(
                self.operation,
                "Update README.md.",
            )
        for content in ("empty", "symlink"):
            script = self.source / "tests/check.py"
            if content == "empty":
                script.write_text("")
            else:
                script.unlink()
                script.symlink_to("support.py")
            git(self.source, "add", ".")
            git(self.source, "commit", "-m", content)
            self.publisher.base_tip.return_value = git(self.source, "rev-parse", "HEAD")
            with self.subTest(content=content), self.assertRaises(Hold):
                self.build()(dict(op=str(uuid4()), attempt=1), "Update README.md.")
        sandbox.assert_not_called()
        self.provider.assert_not_called()

    def test_missing_interpreter_holds_before_checkout_or_inference(self):
        with (
            patch("uif.build.os.access", return_value=False),
            patch("uif.build.resources") as prepare,
            self.assertRaises(Hold),
        ):
            self.build()(self.operation, "Update README.md.")
        prepare.assert_not_called()
        self.publisher.base_tip.assert_not_called()
        self.provider.assert_not_called()

    def test_incomplete_source_change_can_be_corrected_before_qualification(self):
        sandbox = self.checkout()
        self.provider.return_value.ask.side_effect = [
            {"edits": [{"path": "README.md", "old": "original", "new": "corrected"}]},
            {"edits": [{"path": "docs/note.md", "old": "original", "new": "corrected"}]},
            {"findings": []},
        ]
        result = self.build()(self.operation, "Correct README.md and docs/note.md.")
        self.assertEqual(result["paths"], ["README.md", "docs/note.md"])
        sandbox.assert_called_once()

    def test_changed_harness_or_service_path_never_reaches_qualification(self):
        sandbox = self.checkout()
        for path in ("tests/support.py", "src/uif/engine.py", "docs_extra/hidden.md"):

            def out_of_scope(_router, work, _text, _paths, check, **_):
                (work / "README.md").write_text("corrected\n")
                (work / path).write_text("unauthorized\n")
                check()
                self.fail("the route should hold before running qualification")

            with (
                self.subTest(path=path),
                patch("uif.build.run_worker", side_effect=out_of_scope),
                self.assertRaises(Hold),
            ):
                self.build(paths=self.paths + ["tests/", "src/"])(
                    dict(op=str(uuid4()), attempt=1),
                    "Update README.md.",
                )
        sandbox.assert_not_called()

    def test_failed_fixed_command_cannot_supply_a_publication_candidate(self):
        sandbox = self.checkout()
        sandbox.return_value = False

        def unverified(_router, work, _text, _paths, check, **_):
            (work / "README.md").write_text("corrected\n")
            self.assertEqual(check(), "route check 1 failed")
            return ["README.md"]

        with (
            patch("uif.build.run_worker", side_effect=unverified),
            self.assertRaises(Hold),
        ):
            self.build()(self.operation, "Correct README.md.")
        work = self.root / self.operation["op"] / "1"
        self.assertEqual(
            git(work, "rev-parse", "HEAD"), self.publisher.base_tip.return_value
        )
        self.assertIn(
            "RouteCheckFailed",
            [
                call.kwargs["outcome"]
                for call in self.journal.event.call_args_list
                if call.kwargs["stage"] == "route_check"
            ],
        )
