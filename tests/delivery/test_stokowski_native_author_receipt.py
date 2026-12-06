import asyncio
import json
import os
from dataclasses import replace
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from uif.native_model_adapter import ModelResult, TurnKey, Unavailable, UnconfirmedTurn
from uif.provider_pool import ProviderRoute
from uif import stokowski_native_author_receipt
from uif.stokowski_native_author_receipt import (
    AuthorCaptureAuthority, capture_author_postimage, encode_native_author_receipt,
    prepare_author_workspace, restore_native_author_receipt, verify_author_candidate,
)
from uif.stokowski_native_provider_runner import NativeStage


class NativeAuthorReceiptTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.issue = "00000000-0000-0000-0000-000000000135"
        self.scope = "a" * 64
        self.route = ProviderRoute("author-route", "openrouter", "opencode", "free-model",
            "b" * 64, "c" * 64, "d" * 64, "e" * 64,
            "00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002",
            "maldous/uif", frozenset(("author",)))

    async def test_exact_committed_diff_is_bound_to_one_author_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = self._repo(root)
            author = self._stage(root, "investigate", "author")
            turn = TurnKey(self.issue, "investigate", 4, 0, "1" * 32, "opencode", "free-model")
            prepared = await self._prepare(root, author, turn, ("a.txt", "new.txt"))
            (root / "a.txt").write_text("post\n")
            (root / "new.txt").write_text("created\n")
            receipt = await capture_author_postimage(prepared, ModelResult(turn, "author-session", "result"), self._current)
            self._git(root, "add", "-A")
            self._git(root, "commit", "-qm", "candidate")
            candidate = self._git(root, "rev-parse", "HEAD")
            self._git(root, "branch", "-M", "stokowski/uif-1359/candidate")
            checkpoint = self._checkpoint(candidate, base)
            review = self._stage(root, "independent-review", "review")
            verify_author_candidate(root, review, self.route, receipt, checkpoint)
            raw = encode_native_author_receipt(receipt)
            self.assertEqual(
                restore_native_author_receipt(raw, route=self.route, operation=turn.invocation,
                                              session_id="author-session"), receipt,
            )
            tampered = json.loads(raw)
            tampered["changed"] = [*tampered["changed"], tampered["changed"][0]]
            with self.assertRaises(Unavailable):
                restore_native_author_receipt(json.dumps(tampered, sort_keys=True, separators=(",", ":")).encode(),
                                              route=self.route, operation=turn.invocation, session_id="author-session")
            with self.assertRaises(Unavailable):
                restore_native_author_receipt(raw, route=self.route, operation="2" * 32, session_id="author-session")
            with self.assertRaises(Unavailable):
                restore_native_author_receipt(raw, route=self.route, operation=turn.invocation, session_id="other-session")

    async def test_rejects_extra_path_preimage_drift_and_symlink(self):
        for case in ("extra", "missing", "preimage", "symlink", "case"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                base = self._repo(root)
                author = self._stage(root, "investigate", "author")
                turn = TurnKey(self.issue, "investigate", 4, 0, "1" * 32, "opencode", "free-model")
                if case == "preimage":
                    (root / "a.txt").write_text("foreign\n")
                    with self.assertRaises(Unavailable):
                        await self._prepare(root, author, turn, ("a.txt",))
                    continue
                if case == "symlink":
                    (root / "a.txt").unlink()
                    (root / "a.txt").symlink_to("README.md")
                    with self.assertRaises(Unavailable):
                        await self._prepare(root, author, turn, ("a.txt",))
                    continue
                paths = ("a.txt", "new.txt") if case == "missing" else ("a.txt",)
                prepared = await self._prepare(root, author, turn, paths)
                (root / "a.txt").write_text("post\n")
                if case == "missing":
                    (root / "new.txt").write_text("retained then removed\n")
                receipt = await capture_author_postimage(prepared, ModelResult(turn, "author-session", "result"), self._current)
                if case == "extra":
                    (root / "extra.txt").write_text("unbound\n")
                elif case == "missing":
                    (root / "new.txt").unlink()
                else:
                    (root / "A.txt").write_text("case alias\n")
                self._git(root, "add", "-A")
                self._git(root, "commit", "-qm", "candidate")
                candidate = self._git(root, "rev-parse", "HEAD")
                self._git(root, "branch", "-M", "stokowski/uif-1359/candidate")
                with self.assertRaises(Unavailable):
                    verify_author_candidate(root, self._stage(root, "independent-review", "review"), self.route,
                                            receipt, self._checkpoint(candidate, base))

    async def test_rejects_changed_custody_and_postimage_substitution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._repo(root)
            author = self._stage(root, "investigate", "author")
            turn = TurnKey(self.issue, "investigate", 4, 0, "1" * 32, "opencode", "free-model")
            prepared = await self._prepare(root, author, turn, ("a.txt",))
            (root / "a.txt").write_text("post\n")
            async def stale():
                raise Unavailable("stale custody")
            with self.assertRaises(UnconfirmedTurn):
                await capture_author_postimage(prepared, ModelResult(turn, "author-session", "result"), stale)
            receipt = await capture_author_postimage(prepared, ModelResult(turn, "author-session", "result"), self._current)
            (root / "a.txt").write_text("substituted\n")
            self._git(root, "add", "-A")
            self._git(root, "commit", "-qm", "candidate")
            candidate = self._git(root, "rev-parse", "HEAD")
            self._git(root, "branch", "-M", "stokowski/uif-1359/candidate")
            with self.assertRaises(Unavailable):
                verify_author_candidate(root, self._stage(root, "independent-review", "review"), self.route,
                                        receipt, self._checkpoint(candidate, prepared.base_commit))
            with self.assertRaises(Unavailable):
                verify_author_candidate(root, self._stage(root, "independent-review", "review"),
                                        replace(self.route, route_id="aliased-route"), receipt,
                                        self._checkpoint(candidate, prepared.base_commit))

    async def test_rejects_fifo_and_replaced_workspace_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "work"
            root.mkdir()
            self._repo(root)
            author = self._stage(root, "investigate", "author")
            turn = TurnKey(self.issue, "investigate", 4, 0, "1" * 32, "opencode", "free-model")
            prepared = await self._prepare(root, author, turn, ("new.txt",))
            os.mkfifo(root / "new.txt")
            with self.assertRaises(UnconfirmedTurn):
                await asyncio.wait_for(capture_author_postimage(
                    prepared, ModelResult(turn, "author-session", "result"), self._current,
                ), timeout=1)
            (root / "new.txt").unlink()
            moved = root.with_name("moved")
            root.rename(moved)
            root.mkdir()
            with self.assertRaises(UnconfirmedTurn):
                await capture_author_postimage(prepared, ModelResult(turn, "author-session", "result"), self._current)

    async def test_rejects_same_path_same_commit_replacement_after_grant_read(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "work"
            root.mkdir()
            base = self._repo(root)
            author = self._stage(root, "investigate", "author")
            turn = TurnKey(self.issue, "investigate", 4, 0, "1" * 32, "opencode", "free-model")
            info = root.stat()
            identity = (info.st_dev, info.st_ino)
            authority = AuthorCaptureAuthority(base, ("a.txt",), turn.invocation, True, True, identity)
            prepared = await prepare_author_workspace(
                root, author, turn, self.route, authority, self._current, max_file_bytes=4096,
            )
            self.assertEqual(prepared.directory, identity)

            moved = root.rename(root.with_name("original"))
            shutil.copytree(moved, root)
            self.assertEqual(self._git(root, "rev-parse", "HEAD"), base)
            self.assertEqual(self._git(root, "status", "--porcelain"), "")
            with self.assertRaisesRegex(Unavailable, "differs from the granted checkout"):
                await prepare_author_workspace(
                    root, author, turn, self.route, authority, self._current, max_file_bytes=4096,
                )

    async def test_rechecks_granted_inode_after_reading_the_preimage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "work"
            root.mkdir()
            base = self._repo(root)
            author = self._stage(root, "investigate", "author")
            turn = TurnKey(self.issue, "investigate", 4, 0, "1" * 32, "opencode", "free-model")
            info = root.stat()
            authority = AuthorCaptureAuthority(
                base, ("a.txt",), turn.invocation, True, True, (info.st_dev, info.st_ino),
            )
            read_preimage = stokowski_native_author_receipt._same_base_state

            def replace_after_read(*args):
                state = read_preimage(*args)
                shutil.copytree(root.rename(root.with_name("original")), root)
                return state

            with patch.object(stokowski_native_author_receipt, "_same_base_state", side_effect=replace_after_read):
                with self.assertRaisesRegex(Unavailable, "changed during granted checkout capture"):
                    await prepare_author_workspace(
                        root, author, turn, self.route, authority, self._current, max_file_bytes=4096,
                    )

    async def _current(self):
        return None

    def _stage(self, root, state, role):
        mode = "workspace-write" if role == "author" else "plan"
        return NativeStage(self.issue, "UIF-1359", state, role, 4, 0, self.scope, mode, root)

    async def _prepare(self, root, stage, turn, paths):
        base = self._git(root, "rev-parse", "HEAD")
        authority = AuthorCaptureAuthority(base, paths, turn.invocation, True, True)
        return await prepare_author_workspace(root, stage, turn, self.route, authority, self._current, max_file_bytes=4096)

    def _checkpoint(self, candidate, base):
        return {"issue": "UIF-1359", "issue_id": self.issue, "state": "independent-review", "run": 4,
                "scope_sha256": self.scope, "kind": "git", "repo": "maldous/uif", "base": "develop",
                "candidate": candidate, "branch": "stokowski/uif-1359/candidate", "invocation": "2" * 32,
                "integration_baseline": base, "human_context_sha256": "f" * 64}

    def _repo(self, root):
        self._git(root, "init", "-q", "-b", "develop")
        self._git(root, "config", "user.email", "fixture@example.invalid")
        self._git(root, "config", "user.name", "Fixture")
        (root / "a.txt").write_text("base\n")
        (root / "README.md").write_text("base\n")
        self._git(root, "add", "-A")
        self._git(root, "commit", "-qm", "base")
        return self._git(root, "rev-parse", "HEAD")

    def _git(self, root, *args):
        environment = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
        return subprocess.run(["/usr/bin/git", *args], cwd=root, check=True, text=True,
                              capture_output=True, env=environment).stdout.strip()
