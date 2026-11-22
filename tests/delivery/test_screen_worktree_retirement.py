"""Dry-run safeguards on isolated synthetic worktree registries."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "tools/delivery/screen_worktree_retirement.py"
spec = importlib.util.spec_from_file_location("screen_worktrees", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class ScreenWorktree(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "canonical"
        self.repo.mkdir()
        self.placement = self.root / "feature"
        self.placement.mkdir()
        self.git(self.repo, "init", "-q")
        (self.repo / "tracked").write_text("accepted source")
        (self.repo / ".gitignore").write_text("*.evidence\n")
        self.git(self.repo, "add", ".")
        self.commit(self.repo)
        self.base = self.git(self.repo, "rev-parse", "HEAD")

    def git(self, p, *args):
        return subprocess.check_output(["git", "-C", str(p), *args], text=True).strip()

    def commit(self, p):
        self.git(p, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")

    def add(self, name):
        p = self.placement / name
        self.git(self.repo, "worktree", "add", "-q", "--detach", str(p), self.base)
        return p

    def run_screen(self, shared=(), live=()):
        before = self.git(self.repo, "worktree", "list", "--porcelain")
        report = mod.screen(self.repo, self.placement, self.base, shared, live)
        self.assertEqual(before, self.git(self.repo, "worktree", "list", "--porcelain"))
        self.assertFalse(report["host_references_verified"])
        for row in report["observations"]:
            self.assertFalse(row["retirement_authorized"])
        return {row["worktree"]: row for row in report["observations"]}

    def row(self, p, **kwargs):
        return self.run_screen(**kwargs)[str(p)]

    def test_clean_accepted_is_a_review_candidate_only(self):
        p = self.add("accepted")
        self.assertEqual(self.row(p)["finding"], "candidate-for-independent-review")
        self.assertTrue(p.is_dir())

    def test_canonical_checkout(self):
        self.assertIn("canonical", self.row(self.repo)["reasons"])

    def test_explicit_shared_directory(self):
        p = self.add("shared")
        self.assertIn("shared-or-explicit-protected-path", self.row(p, shared=[p])["reasons"])

    def test_dirty_tracked_file(self):
        p = self.add("dirty")
        (p / "tracked").write_text("dirty")
        self.assertIn("dirty-or-untracked", self.row(p)["reasons"])

    def test_untracked_file(self):
        p = self.add("untracked")
        (p / "new").write_text("unique")
        self.assertIn("dirty-or-untracked", self.row(p)["reasons"])

    def test_ignored_evidence(self):
        p = self.add("ignored")
        (p / "private.evidence").write_text("unique fixture")
        self.assertIn("ignored-evidence", self.row(p)["reasons"])

    def test_sole_unpublished_detached(self):
        p = self.add("unique")
        (p / "tracked").write_text("new revision")
        self.git(p, "add", "tracked")
        self.commit(p)
        self.assertIn("sole-unpublished-object-risk", self.row(p)["reasons"])

    def test_unaccepted_with_branch_is_held(self):
        p = self.add("unique-with-ref")
        (p / "tracked").write_text("new revision")
        self.git(p, "add", "tracked")
        self.commit(p)
        self.git(self.repo, "branch", "fixture/topic", self.git(p, "rev-parse", "HEAD"))
        r = self.row(p)["reasons"]
        self.assertIn("not-in-accepted-ancestry", r)
        self.assertNotIn("sole-unpublished-object-risk", r)

    def test_live_ref_holds_even_accepted_commit(self):
        p = self.add("live")
        self.git(self.repo, "branch", "fixture/live", self.base)
        self.assertIn("live-ref", self.row(p, live=["refs/heads/fixture/live"])["reasons"])

    def test_locked_registry(self):
        p = self.add("locked")
        self.git(self.repo, "worktree", "lock", str(p))
        self.assertIn("registry-locked", self.row(p)["reasons"])

    def test_prunable_missing_path(self):
        p = self.add("missing")
        shutil.rmtree(p)
        self.assertIn("missing-or-prunable", self.row(p)["reasons"])

    def test_wrong_placement(self):
        p = self.add("not-approved-placement")
        r = mod.screen(self.repo, self.root / "separate", self.base)
        entry = next(row for row in r["observations"] if row["worktree"] == str(p))
        self.assertIn("not-in-verified-placement", entry["reasons"])

    def test_registry_with_spaces(self):
        p = self.add("candidate with spaces")
        self.assertEqual(self.row(p)["finding"], "candidate-for-independent-review")

    def test_shared_alternates_hold_every_checkout(self):
        p = self.add("shared-objects")
        common = self.repo / ".git/objects/info"
        common.mkdir(exist_ok=True)
        alternate = self.root / "external-objects"
        alternate.mkdir()
        (common / "alternates").write_text(str(alternate) + "\n")
        self.assertIn("shared-alternate-object-store", self.row(p)["reasons"])

    def test_cli_rejects_missing_live_ref(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--placement",
             str(self.placement), "--accepted-commit", self.base, "--live-ref",
             "refs/heads/nonexistent"], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["finding"], "blocked")

    def test_assume_unchanged_is_held_even_when_porcelain_omits_edit(self):
        p = self.add("assume-unchanged")
        self.git(p, "update-index", "--assume-unchanged", "tracked")
        (p / "tracked").write_text("hidden fixture edit")
        self.assertEqual(self.git(p, "status", "--porcelain"), "")
        self.assertIn("assume-unchanged-index-entry", self.row(p)["reasons"])

    def test_skip_worktree_is_held_even_when_porcelain_omits_edit(self):
        p = self.add("skip-worktree")
        self.git(p, "update-index", "--skip-worktree", "tracked")
        (p / "tracked").write_text("hidden fixture edit")
        self.assertEqual(self.git(p, "status", "--porcelain"), "")
        self.assertIn("skip-worktree-index-entry", self.row(p)["reasons"])

    def test_sparse_index_configuration_is_held(self):
        p = self.add("sparse")
        self.git(p, "config", "index.sparse", "true")
        self.assertIn("sparse-checkout-or-index", self.row(p)["reasons"])

    def test_gitlink_is_held_even_with_ignore_configuration(self):
        p = self.add("gitlink")
        self.git(p, "config", "diff.ignoreSubmodules", "all")
        self.git(p, "update-index", "--add", "--cacheinfo",
                 "160000," + self.base + ",nested")
        self.assertIn("submodule-or-gitlink-ownership-unverified", self.row(p)["reasons"])

    def test_object_directory_override_requires_a_hold(self):
        p = self.add("object-override")
        copied = self.root / "object-cache"
        shutil.copytree(self.repo / ".git/objects", copied)
        with patch.dict(os.environ, {"GIT_OBJECT_DIRECTORY": str(copied)}):
            r = self.row(p)
            self.assertEqual(r["finding"], "hold")
            self.assertIn("noncanonical-or-redirected-object-store", r["reasons"])

    def test_private_git_metadata_guard_is_distinct_from_object_hold(self):
        p = self.add("linked-metadata")
        self.assertEqual(self.row(p)["finding"], "candidate-for-independent-review")
        real_git = mod.git

        def simulate_unrelated_link_metadata(repo, *args, **kwargs):
            if repo == p and args == ("rev-parse", "--absolute-git-dir"):
                return subprocess.CompletedProcess([], 0, stdout=bytes(self.repo / ".git") + b"\n")
            return real_git(repo, *args, **kwargs)

        with patch.object(mod, "git", side_effect=simulate_unrelated_link_metadata):
            r = self.row(p)
            self.assertEqual(r["finding"], "hold")
            self.assertIn("linked-private-metadata-unverified", r["reasons"])
            self.assertNotIn("noncanonical-or-redirected-object-store", r["reasons"])
