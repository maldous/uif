import tempfile
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from offmenu_local_runner import _test_summary, run_checks


class LocalRunnerContract(unittest.TestCase):
    def test_unrecognized_tree_rejected_before_execution(self):
        from offmenu_local_runner import check_toolchain
        with tempfile.TemporaryDirectory() as directory, patch("offmenu_local_runner._run") as run:
            with self.assertRaisesRegex(ValueError, "unqualified tool tree"):
                check_toolchain(None, Path(directory))
            run.assert_not_called()

    @patch("offmenu_local_runner.tool_digest", return_value=__import__("offmenu_local_runner").TOOL_DIGEST)
    def test_version_probes_require_exact_success(self, digest):
        from offmenu_local_runner import check_toolchain, TOOLCHAIN
        good = [(0, b"v24.22.3\n"), (0, b"11.19.1\n")]
        with patch("offmenu_local_runner._run", side_effect=good):
            self.assertEqual(check_toolchain(None, HERE.resolve()), TOOLCHAIN)
        for values in ([(0, b"v24.24.0")], [good[0], (0, b"11.21.3")],
                       [good[0], (1, b"11.19.1")]):
            with patch("offmenu_local_runner._run", side_effect=values):
                with self.assertRaisesRegex(ValueError, "unqualified"):
                    check_toolchain(None, HERE.resolve())

    def test_requires_private_cache_and_gitless_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("source", "cache", "scratch"):
                (root / name).mkdir(mode=0o700)
            (root / "source" / "package-lock.json").write_text("{}\n")
            with self.assertRaisesRegex(ValueError, "_cacache"):
                run_checks(root / "source", root / "cache", root / "scratch", tools=root)
            (root / "cache" / "_cacache").mkdir()
            (root / "source" / ".git").mkdir()
            with self.assertRaisesRegex(ValueError, "\\.git"):
                run_checks(root / "source", root / "cache", root / "scratch", tools=root)

    def test_test_summary_rejects_empty_failure_or_skip(self):
        _test_summary(b"# tests 2\n# pass 2\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n")
        for log in (b"# tests 0\n# pass 0\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n",
                    b"# tests 2\n# pass 1\n# fail 1\n# cancelled 0\n# skipped 0\n# todo 0\n",
                    b"# tests 2\n# pass 2\n# fail 0\n# cancelled 0\n# skipped 1\n# todo 0\n",
                    b"# tests 2\n# pass 2\n# fail 0\n# skipped 0\n# todo 0\n"):
            with self.subTest(log=log):
                with self.assertRaises(ValueError):
                    _test_summary(log)


if __name__ == "__main__":
    unittest.main()
