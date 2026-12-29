"""Build tests use generated files and an independent local Git fixture."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
from uuid import uuid4

from uif.build import Build, contract, destination, git, resources
from uif.engine import Hold
from uif.release import package
from uif.rollout import replace_link
from uif.service import read


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / "fixture"
        self.source.mkdir()
        git(self.source, "init", "-b", "develop")
        for name in ("README.md", "src/uif/__init__.py", "systemd/uif.service"):
            path = self.source / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text("original\n")
        git(self.source, "add", ".")
        git(self.source, "commit", "-m", "fixture")
        self.base = git(self.source, "rev-parse", "HEAD")

    def test_pressure_stops_build(self):
        with self.assertRaises(Hold):
            resources(self.root, memory=1)
        with patch("uif.build.shutil.disk_usage") as usage:
            usage.return_value.free = 0
            with self.assertRaises(Hold):
                resources(self.root)

    def test_no_claim_from_source_for_deployment_or_upload(self):
        for task in (
            "Upload the page to our site",
            "Release a package",
            "Deploy documentation",
        ):
            self.assertEqual(contract(task, ["README.md"]), "external")
            with self.assertRaises(Hold):
                destination(dict(paths=["README.md"], contract="source"), task)
        self.assertEqual(contract("Change behavior", ["src/uif/engine.py"]), "service")
        self.assertEqual(contract("Edit instructions", ["AGENTS.md"]), "instructions")

    def test_deterministic_release_and_rollback_pointer(self):
        first, second = self.root / "one", self.root / "two"
        self.assertEqual(
            package(self.source, first, self.base),
            package(self.source, second, self.base),
        )
        replace_link(first, "current", self.base)
        self.assertEqual((first / "current").resolve(), first / self.base)
        (self.source / "README.md").write_text("dirty")
        with self.assertRaises(ValueError):
            package(self.source, self.root / "three", self.base)

    def test_credential_custody(self):
        path = self.root / "fixture.dat"
        path.write_text("fixture")
        path.chmod(0o600)
        self.assertEqual(read(path), "fixture")
        symlink = self.root / "link"
        symlink.symlink_to(path)
        with self.assertRaises(Hold):
            read(symlink)
        symlink.unlink()
        symlink.hardlink_to(path)
        with self.assertRaises(Hold):
            read(path)
        symlink.unlink()
        path.chmod(0o644)
        with self.assertRaises(Hold):
            read(path)

    def test_git_candidate_requires_actual_reviewed_diff(self):
        def clone_local(root, *args):
            if args[0] == "clone":
                return git(root, "clone", "--no-local", "--", str(self.source), ".")
            return git(root, *args)

        journal = Mock(root=self.root)
        pub = Mock()
        pub.policy.repository = "synthetic-owner/fixture"
        pub.policy.base_branch = "develop"
        pub.base_tip.return_value = self.base
        op = dict(op=str(uuid4()), attempt=1)
        provider = Mock()
        provider.return_value.ask.side_effect = [
            {"edits": [{"path": "README.md", "old": "original", "new": "corrected"}]},
            {"findings": []},
        ]
        with (
            patch("uif.build.git", side_effect=clone_local),
            patch("uif.build.resources"),
            patch("uif.build.qualify", return_value=None),
            redirect_stdout(StringIO()),
        ):
            result = Build(journal, pub, provider)(op, "Correct README.md text")
            self.assertEqual(result["paths"], ["README.md"])
            work = Path(result["checkout"])
            self.assertEqual(git(work, "rev-parse", "HEAD^"), self.base)
            self.assertEqual(
                git(work, "rev-parse", "HEAD^{tree}"),
                result["target"]["candidate_tree"],
            )
            self.assertEqual((self.source / "README.md").read_text(), "original\n")
            self.assertNotEqual(
                (work / "README.md").stat().st_ino,
                (self.source / "README.md").stat().st_ino,
            )
            op["attempt"] = 2
            with (
                patch("uif.build.run_worker", return_value=["README.md"]),
                self.assertRaises(Hold),
            ):
                Build(journal, pub, provider)(op, "Correct README.md text")
