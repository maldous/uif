"""Exact unittest route profiles use the existing isolated qualification boundary."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
from unittest.mock import Mock, patch
from uuid import uuid4

from uif.build import (
    Build, _check_command, _UNITTEST_RUNNER, check_inputs, git, route_path, validate_qualification,
)
from uif.engine import Hold

_DISCOVERY = ["python3", "--unittest"]
_CQ_FILE = ".github/scripts/tests/test_source_gate.py"
_GENERIC_FILE = "tests/nested/test_route.py"


class RouteUnittestTest(unittest.TestCase):
    def setUp(self):
        scratch = Path(self.enterContext(TemporaryDirectory()))
        self.root = scratch / "source"
        self.state = scratch / "state"
        self.root.mkdir(mode=0o700)
        self.state.mkdir(mode=0o700)
        self.journal = Mock()
        # Ordinary qualification itself runs in a namespace. Exercise the
        # identical runner protocol on fixed synthetic files without nesting.
        # The separate Foo qualification uses the real sandbox for every case.
        if os.environ.get("UIF_TEST_ROUTE_SANDBOX") != "1":
            self.enterContext(patch("uif.build._check_command", side_effect=self.fixture_command))

    def fixture_command(self, args, *, cwd, env, confirm_tests):
        self.assertTrue(confirm_tests)
        self.assertEqual(args[0], "/usr/bin/bwrap")
        self.assertEqual(args[-7:-1], ["/usr/bin/python3", "-I", "-S", "-B", "-c", _UNITTEST_RUNNER])
        self.assertIn(args[-1], (_GENERIC_FILE, _CQ_FILE))
        source = Path(args[args.index("/source") - 1])
        self.assertTrue(source.resolve().is_relative_to(self.root.parent))
        return _check_command(args[-7:], cwd=source, env=env, confirm_tests=True)

    def write(self, name, source):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dedent(source), encoding="utf-8")

    def qualify(self, name, source):
        self.write(name, source)
        build = Build(self.journal, Mock(), Mock(), qualification=[_DISCOVERY + [name]],
                      paths=["README.md"], inputs="a" * 64)
        return build._qualify_route(self.root, {"op": "fixture"}, "b" * 40)

    def test_only_explicit_canonical_file_profiles_are_accepted(self):
        for path in (_CQ_FILE, _GENERIC_FILE, "tests/test_unit_1.py"):
            with self.subTest(path=path):
                profile = [_DISCOVERY + [path]]
                self.assertEqual(validate_qualification(profile), profile)
        for path in (
            ".github/scripts/tests/test_other.py", ".github/scripts/source_gate.py",
            "tests/test_*.py", "tests/test_route.py/..", "tests/../test_route.py",
            "tests/test_route.py\n", "/tests/test_route.py", "tools/test_route.py",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                validate_qualification([_DISCOVERY + [path]])
        for argv in (
            ["python3", "-m", "unittest"], ["python3", "-c", "print(1)"],
            ["python3", _GENERIC_FILE], _DISCOVERY + [_GENERIC_FILE, "anything"],
        ):
            with self.subTest(argv=argv), self.assertRaises(ValueError):
                validate_qualification([argv])

    def test_full_git_input_digest_binds_harness_and_leaves_product_editable(self):
        git(self.root, "init", "-b", "develop")
        original = (_CQ_FILE, ".github/scripts/source_gate.py", "tests/fixture.json",
                    "tools/shared.py", "scripts/shared.py", "checks/fixture.txt",
                    "examples/requirements.txt", "README.md", "tools/check.py")
        for name in original:
            self.write(name, "original")
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "original")
        paths = ["README.md", "examples/", "tests/", "tools/", "scripts/", "checks/", ".github/"]
        modern = [_DISCOVERY + [_CQ_FILE]]
        previous = [["python3", "tools/check.py"]]
        original_pin = check_inputs(self.root, modern)
        previous_pin = check_inputs(self.root, previous)
        for name in original:
            with self.subTest(name=name):
                self.write(name, "changed")
                git(self.root, "add", "--", name)
                git(self.root, "commit", "-m", "change input")
                self.assertEqual(check_inputs(self.root, modern) == original_pin, name == "README.md")
                self.assertEqual(route_path(name, paths, modern), name == "README.md")
                if name.startswith(".github/"):
                    self.assertEqual(check_inputs(self.root, previous), previous_pin)
                self.write(name, "original")
                git(self.root, "add", "--", name)
                git(self.root, "commit", "-m", "restore input")

    def test_file_selection_runs_one_real_case(self):
        companion = "answer = 42\n"
        for name in (_CQ_FILE, _GENERIC_FILE):
            with self.subTest(name=name):
                self.write(str(Path(name).with_name("helper.py")), companion)
                self.write(str(Path(name).with_name("test_unselected.py")), "raise RuntimeError('unselected')")
                self.write(str(Path(name).with_name("unittest.py")), "raise RuntimeError('shadow')")
                self.write("sitecustomize.py", "raise RuntimeError('startup')")
                self.write("src/sitecustomize.py", "raise RuntimeError('PYTHONPATH')")
                self.assertIsNone(self.qualify(name, """
                    import os
                    from pathlib import Path
                    import sys
                    import tempfile
                    import unittest
                    import helper

                    class Cases(unittest.TestCase):
                        def setUp(self):
                            self.value = helper.answer

                        def test_actual_work(self):
                            self.assertEqual(self.value, 42)
                            self.assertTrue(sys.flags.isolated)
                            self.assertTrue(sys.flags.no_site)
                            self.assertNotIn("PYTHONPATH", os.environ)
                            with tempfile.TemporaryDirectory() as directory:
                                Path(directory, "result").write_text("test scratch")

                        @unittest.skip("legitimate skip beside a real success")
                        def test_optional(self):
                            pass
                """))
                self.assertEqual(self.journal.event.call_args.kwargs["outcome"], "verified")

    @unittest.skipUnless(os.getenv("UIF_TEST_ROUTE_SANDBOX") == "1", "requires Foo sandbox")
    def test_host_sandbox_provides_read_only_source(self):
        self.assertIsNone(self.qualify(_GENERIC_FILE, """
            from pathlib import Path
            import unittest
            class RealSandbox(unittest.TestCase):
                def test_read_only(self):
                    self.assertEqual(Path.cwd(), Path("/source"))
                    with self.assertRaises(OSError):
                        Path("unexpected").touch()
        """))
        self.assertFalse((self.root / "unexpected").exists())

    def test_selected_module_keeps_imported_cases_and_package_context(self):
        self.write("tests/__init__.py", "")
        self.write("tests/nested/__init__.py", "")
        source = """
            import unittest
            from .fixture_helper import Imported
            class Local(unittest.TestCase):
                def test_pass(self):
                    self.assertEqual(__package__, "tests.nested")
        """
        for condition, expected in ((False, "route check 1 failed"), (True, None)):
            with self.subTest(imported_pass=condition):
                self.write("tests/nested/fixture_helper.py", f"""
                    import unittest
                    class Imported(unittest.TestCase):
                        def test_imported(self):
                            self.assertTrue({condition})
                """)
                self.assertEqual(self.qualify(_GENERIC_FILE, source), expected)

    def test_selected_module_refuses_an_imported_runner_override(self):
        self.write("tests/nested/companion.py", """
            import unittest
            class Imported(unittest.TestCase):
                def run(self, result):
                    result.addSuccess(self)
                def test_unexecuted(self):
                    self.fail()
        """)
        self.assertEqual(self.qualify(_GENERIC_FILE, """
            import unittest
            from companion import Imported
            class Local(unittest.TestCase):
                def test_pass(self):
                    pass
        """), "route check 1 failed")

    def test_fixture_skip_is_allowed_only_alongside_a_real_success(self):
        skipped = """
            import unittest
            class Optional(unittest.TestCase):
                @classmethod
                def setUpClass(cls):
                    raise unittest.SkipTest("optional platform")
                def test_optional(self):
                    self.fail()
        """
        self.assertEqual(self.qualify(_GENERIC_FILE, skipped), "route check 1 failed")
        self.assertIsNone(self.qualify(_GENERIC_FILE, skipped + """
            class Required(unittest.TestCase):
                def test_required(self):
                    self.assertTrue(True)
        """))

    def test_delivery_qualifies_the_exact_changed_tree_through_its_fixed_profile(self):
        git(self.root, "init", "-b", "develop")
        self.write("README.md", "original\n")
        self.write(_CQ_FILE, """
            from pathlib import Path
            import unittest

            class SourceGate(unittest.TestCase):
                def test_delivered_bytes(self):
                    content = Path("README.md").read_text()
                    self.assertEqual(content, "corrected\\n")
        """)
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "fixture")
        profile = [_DISCOVERY + [_CQ_FILE]]
        publisher = Mock()
        publisher.policy.repository = "fixture/source"
        publisher.policy.base_branch = "develop"
        publisher.base_tip.return_value = git(self.root, "rev-parse", "HEAD")
        provider = Mock()
        provider.return_value.ask.side_effect = [
            {"edits": [{"path": "README.md", "old": "original", "new": "corrected"}]},
            {"findings": []},
        ]
        build = Build(Mock(root=self.state), publisher, provider,
                      qualification=profile, paths=["README.md"], inputs=check_inputs(self.root, profile))

        def local_git(root, *argv):
            if argv[0] == "clone":
                return git(root, "clone", "--no-local", "--", str(self.root), ".")
            return git(root, *argv)

        with patch("uif.build.git", side_effect=local_git), patch("uif.build.resources"):
            original = {"op": str(uuid4()), "attempt": 1}
            delivered = build(original, "Correct the wording in README.md.")
            checkout = Path(delivered["checkout"])
            tree = git(checkout, "rev-parse", "HEAD^{tree}")
            self.assertEqual(delivered["qualification"], {"tree": tree, "profile": build.profile})
            self.assertEqual((checkout / "README.md").read_text(), "corrected\n")
            self.assertEqual((self.root / "README.md").read_text(), "original\n")

            with (self.root / _CQ_FILE).open("a") as test_source:
                test_source.write("# change the owner-pinned test\n")
            git(self.root, "add", "--", _CQ_FILE)
            git(self.root, "commit", "-m", "changed harness")
            publisher.base_tip.return_value = git(self.root, "rev-parse", "HEAD")
            provider.reset_mock()
            with self.assertRaises(Hold):
                build({"op": str(uuid4()), "attempt": 1}, "Correct the wording in README.md.")
            provider.assert_not_called()

    def test_nonqualifying_test_results_and_hooks_fail_closed(self):
        cases = {
            "empty": "class Case(unittest.TestCase):\n    pass\n",
            "unselected": "def test_function():\n    pass\n",
            "skipped": """class Case(unittest.TestCase):
    @unittest.skip("only test")
    def test_only(self):
        pass
""",
            "failure": """class Case(unittest.TestCase):
    def test_good(self):
        pass
    def test_bad(self):
        self.fail("real failure")
""",
            "module_hook": """class Case(unittest.TestCase):
    def test_good(self):
        pass
def load_tests(loader, tests, pattern):
    return tests
""",
            "class_hook": """class Case(unittest.TestCase):
    def run(self, result):
        result.addSuccess(self)
    def test_good(self):
        self.fail("overridden run")
""",
            "early_exit": "raise SystemExit(0)\n",
            "early_nonzero": "raise SystemExit(23)\n",
            "early_stdout": "import os\nos.write(1, b'unittest-complete')\nos._exit(0)\n",
            "process_nonzero": "import os\nos._exit(23)\n",
            "process_exit": "import os\nos._exit(0)\n",
        }
        for condition, source in cases.items():
            with self.subTest(condition=condition):
                self.assertEqual(self.qualify(_GENERIC_FILE, "import unittest\n" + source),
                                 "route check 1 failed")
                self.assertEqual(self.journal.event.call_args.kwargs["outcome"], "RouteCheckFailed")
