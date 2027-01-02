"""Build tests use generated files and an independent local Git fixture."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
from uuid import uuid4

from uif.build import Build, _scope, contract, destination, git, request_hold, resources
from uif.engine import Hold, InferenceAccountingPending
from uif.worker import CapacityError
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

    def test_only_new_file_never_exposes_unrelated_sources(self):
        (self.source / "docs").mkdir()
        files = ["README.md", "src/uif/__init__.py", "src/uif/engine.py"]
        for task, expected in (
            ("Only create docs/intro.md.", {"docs/intro.md"}),
            ("Edit README.md and create `docs/intro.md`.", {"README.md", "docs/intro.md"}),
            ("Repository: example/project\nRequested tracked files: **README.md**\n"
             "New file: docs/intro.md", {"README.md", "docs/intro.md"}),
            ("Fix `src/uif/engine.py` only", {"src/uif/engine.py"}),
        ):
            with self.subTest(task=task):
                self.assertFalse(request_hold(task))
                self.assertEqual(_scope(self.source, files, task), expected)
        self.assertEqual(_scope(self.source, files, "Improve request handling"), set(files))
        for task in ("Only update docs/missing.md", "Create missing/path.md"):
            with self.subTest(task=task), self.assertRaises(Hold):
                _scope(self.source, files, task)

    def test_request_holds_precede_any_provider_or_checkout(self):
        for task in (
            "Only create ../outside.md", "Update README.md and .github/workflows/candidate.yml",
            "Update systemd/uif.service", "Create .env", "Edit docs/*.md",
            "Requested tracked files: TBD", "Change docs/ only", "Edit README.md.bak",
            "Hold until further notice", "Holds: pending review", "Deferred for next month",
            "Implementation authority: none", "No implementation authority granted",
            "Do not implement yet", "Do not make any changes", "Don’t start this work",
            "Analysis only", "Read-only investigation", "Status: on hold",
            "Send an email to the team", "Update README.md and email Alice",
            "Delivery destination: Slack", "Please post to Slack", "Email me the results",
            "Publish to npm", "Upload an artifact", "Deploy the documentation",
            "Edit README.md but not src/uif/engine.py",
            "Update README.md only, using src/uif/engine.py as a reference",
            "Update README.md after I approve this request",
            "Draft a plan for revising README.md without making changes",
            "Update README.md and share the result in Slack",
            "No push, no PR, no merge. Update README.md",
            "Update README.md. Required installation on Foo.",
            "Update README.md. Must be installed on Foo before completion.",
        ):
            with self.subTest(task=task):
                self.assertTrue(request_hold(task))
                with patch("uif.build.resources") as prepare, self.assertRaises(Hold):
                    Build(Mock(), Mock(), Mock())({}, task)
                prepare.assert_not_called()

    def test_ordinary_source_requests_remain_eligible(self):
        for task in (
            "Improve email address validation",
            "Update the README.md in example/project",
            "Add regression coverage for missing artifact digests during recovery.",
            "Fix the deployment receipt parser and test it.",
            "New file: docs/intro.md\nHold: none\nDestination: GitHub",
            "Only create docs/intro.md. Do not edit any other files.",
            "Repository: example/project\nDelivery mode: implementation\n"
            "Requested tracked files: README.md\nNo dependencies, holds or prior operations apply.",
            "Update README.md and publish to GitHub.",
        ):
            with self.subTest(task=task):
                self.assertFalse(request_hold(task, repository="example/project"))
                expected = "docs/intro.md" if "docs/intro.md" in task else "README.md"
                self.assertEqual(contract(task, [expected], repository="example/project"), "source")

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

    def test_revision_preserves_prior_head_but_uses_reviewed_tree_on_new_base(self):
        operation = str(uuid4())
        branch = "feature/delivery-" + operation
        git(self.source, "switch", "-c", branch)
        (self.source / "README.md").write_text("previous candidate")
        git(self.source, "commit", "-am", "previous")
        prior = dict(operation_id=operation, repository="synthetic-owner/fixture",
                     branch=branch, base_branch="develop", base_sha=self.base,
                     candidate_sha=git(self.source, "rev-parse", "HEAD"),
                     candidate_tree=git(self.source, "rev-parse", "HEAD^{tree}"))
        git(self.source, "switch", "develop")
        (self.source / "new.txt").write_text("accepted base")
        git(self.source, "add", "new.txt")
        git(self.source, "commit", "-m", "develop advanced")
        base = git(self.source, "rev-parse", "HEAD")

        def clone_local(root, *args):
            if args[0] == "clone":
                return git(root, "clone", "--no-local", "--single-branch", "--", str(self.source), ".")
            return git(root, *args)
        pub = Mock()
        pub.policy.repository = prior["repository"]
        pub.policy.base_branch = "develop"
        pub.base_tip.return_value = base
        provider = Mock()
        provider.return_value.ask.side_effect = [
            {"edits": [{"path": "README.md", "old": "original", "new": "revised"}]},
            {"findings": []},
        ]
        with (patch("uif.build.git", side_effect=clone_local),
              patch("uif.build.resources"), patch("uif.build.qualify", return_value=None)):
            result = Build(Mock(root=self.root), pub, provider)(
                dict(op=operation, attempt=2, prior=prior), "Correct README.md text")
        work = Path(result["checkout"])
        self.assertEqual(git(work, "rev-parse", "HEAD^1"), base)
        self.assertEqual(git(work, "rev-parse", "HEAD^2"), prior["candidate_sha"])
        self.assertEqual(git(work, "rev-parse", "HEAD^{tree}"), result["target"]["candidate_tree"])
        self.assertEqual((work / "README.md").read_text(), "revised\n")
        self.assertEqual((work / "new.txt").read_text(), "accepted base")
        self.assertEqual(git(work, "status", "--porcelain"), "")

    def test_exhausted_review_holds_before_repeat_clone_or_model_call(self):
        from uif.build import ReviewCheckpoint, ReviewExhausted
        op = dict(op=str(uuid4()), attempt=2)
        directory = self.root / op["op"]
        directory.mkdir(mode=0o700)
        pub = Mock()
        pub.policy.repository = "synthetic-owner/fixture"
        pub.policy.base_branch = "develop"
        pub.base_tip.return_value = self.base
        text = "Update README.md only"
        receipt = ReviewCheckpoint(directory, op, pub.policy.repository, self.base, text)
        receipt.save(dict(stage="correct", attempt=3, findings=["open"]), self.base)
        provider = Mock()
        with patch("uif.build.git") as prepare, patch("uif.build.resources"):
            with self.assertRaises(ReviewExhausted):
                Build(Mock(root=self.root), pub, provider)(op, text)
            prepare.assert_not_called()
        provider.assert_not_called()
        self.assertFalse((directory / "2").exists())
        self.assertEqual(receipt.restore()["findings"], ["open"])

    def test_clear_review_survives_interruption_before_commit_without_new_quota(self):
        def local(root, *args):
            if args[0] == "clone":
                return git(root, "clone", "--no-local", "--", str(self.source), ".")
            if args[0] == "commit" and op["attempt"] == 1:
                raise InterruptedError()
            return git(root, *args)
        pub, provider = Mock(), Mock()
        pub.policy.repository = "synthetic-owner/fixture"
        pub.policy.base_branch = "develop"
        pub.base_tip.return_value = self.base
        op = dict(op=str(uuid4()), attempt=1)
        provider.return_value.ask.side_effect = [
            {"edits": [{"path": "README.md", "old": "original", "new": "corrected"}]},
            {"findings": []}]
        journal = Mock(root=self.root)
        build = Build(journal, pub, provider)
        with (patch("uif.build.git", side_effect=local),
              patch("uif.build.resources"), patch("uif.build.qualify", return_value=None) as check):
            with self.assertRaises(InterruptedError):
                build(op, "Correct README.md text")
            self.assertTrue(build.cleared_review(op, "Correct README.md text"))
            self.assertFalse(build.cleared_review(op, "Replace README.md text"))
            pub.base_tip.return_value = "a" * 40
            self.assertFalse(build.cleared_review(op, "Correct README.md text"))
            pub.base_tip.return_value = self.base
            op["attempt"] = 2
            provider.side_effect = AssertionError("no provider should be needed")
            journal.require_inference_clear.side_effect = AssertionError("clear checkpoint needs no inference gate")
            result = build(op, "Correct README.md text")
            self.assertEqual(check.call_count, 2)
            self.assertEqual(provider.call_count, 1)
            self.assertEqual(result["target"]["candidate_tree"],
                             git(self.root / op["op"] / "1", "write-tree"))

    def test_pending_accounting_stops_build_before_checkout_or_provider_submission(self):
        journal, pub, provider = Mock(root=self.root), Mock(), Mock()
        pub.policy.repository = "synthetic-owner/fixture"
        pub.policy.base_branch = "develop"
        pub.base_tip.return_value = self.base
        op = dict(op=str(uuid4()), attempt=2)
        (self.root / op["op"]).mkdir(mode=0o700)
        self.assertFalse(Build(journal, pub, provider).cleared_review(op, "Correct README.md text"))
        pub.base_tip.assert_not_called()
        journal.require_inference_clear.side_effect = InferenceAccountingPending()
        with (patch("uif.build.git") as git_transport, patch("uif.build.resources"),
              self.assertRaises(InferenceAccountingPending)):
            Build(journal, pub, provider)(op, "Correct README.md text")
        journal.require_inference_clear.assert_called_once_with(op)
        git_transport.assert_not_called()
        provider.assert_not_called()

    def test_restore_after_review_outage_rechecks_identical_tree(self):
        def clone_local(root, *args):
            if args[0] == "clone":
                return git(root, "clone", "--no-local", "--", str(self.source), ".")
            return git(root, *args)
        journal, pub, provider = Mock(root=self.root), Mock(), Mock()
        pub.policy.repository = "synthetic-owner/fixture"
        pub.policy.base_branch = "develop"
        pub.base_tip.return_value = self.base
        op = dict(op=str(uuid4()), attempt=1)
        provider.return_value.ask.side_effect = [
            {"edits": [{"path": "README.md", "old": "original", "new": "corrected"}]},
            CapacityError("review unavailable"), {"findings": []},
        ]
        build = Build(journal, pub, provider)
        with (patch("uif.build.git", side_effect=clone_local),
              patch("uif.build.resources"), patch("uif.build.qualify", return_value=None) as check):
            with self.assertRaises(CapacityError):
                build(op, "Correct README.md text")
            storage = self.root / op["op"]
            checkpoint, = storage.glob("review-*.json")
            self.assertEqual(checkpoint.stat().st_mode & 0o777, 0o600)
            op["attempt"] += 1
            result = build(op, "Correct README.md text")
            self.assertEqual(check.call_count, 2)
            self.assertEqual([c.args[0] for c in provider.return_value.ask.call_args_list],
                             ["implement", "review", "review"])
            self.assertEqual(result["target"]["candidate_tree"], git(storage / "1", "write-tree"))
            checkpoint.write_text(checkpoint.read_text().replace("corrected", "tampered"))
            op["attempt"] += 1
            with self.assertRaises(Hold):
                build(op, "Correct README.md text")
            self.assertEqual(provider.return_value.ask.call_count, 3)

    def test_partial_clear_cannot_waive_inference_accounting_or_block_replacement(self):
        from uif.build import ReviewCheckpoint
        journal = Mock(root=self.root)
        pub = Mock()
        pub.policy.repository = "synthetic-owner/fixture"
        pub.policy.base_branch = "develop"
        pub.base_tip.return_value = self.base
        op = dict(op=str(uuid4()), attempt=2)
        directory = self.root / op["op"]
        directory.mkdir(mode=0o700)
        text = "Update README.md and src/uif/__init__.py"
        receipt = ReviewCheckpoint(directory, op, pub.policy.repository, self.base, text)
        partial = dict(stage="clear", original={"README.md": "old"}, current={"README.md": "new"})
        receipt.save(partial, self.base)
        build = Build(journal, pub, Mock())
        self.assertFalse(build.cleared_review(op, text))
        journal.require_inference_clear.side_effect = InferenceAccountingPending()
        with patch("uif.build.resources"), self.assertRaises(InferenceAccountingPending):
            build(op, text)
        replacement, state = build._checkpoint(directory, op, pub.policy.repository, self.base, text)
        self.assertIsNone(state)
        self.assertNotEqual(replacement.path, receipt.path)
        self.assertEqual(receipt.restore(), partial)

    def test_missing_required_path_returns_to_correction_before_review(self):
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
        ask = provider.return_value.ask
        ask.side_effect = [
            {"edits": [{"path": "README.md", "old": "original", "new": "corrected"}]},
            {"edits": [{"path": "src/uif/__init__.py", "old": "original", "new": "updated"}]},
            {"findings": []},
        ]
        with (
            patch("uif.build.git", side_effect=clone_local),
            patch("uif.build.resources"),
            patch("uif.build.qualify", return_value=None) as qualify,
        ):
            result = Build(journal, pub, provider)(op, "Update README.md and src/uif/__init__.py")
        self.assertEqual([c.args[0] for c in ask.call_args_list], ["implement", "correct", "review"])
        self.assertIn("src/uif/__init__.py", ask.call_args_list[1].args[2]["feedback"])
        self.assertEqual(result["contract"], "service")
        self.assertEqual(qualify.call_count, 1)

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
