from asyncio import run
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from uif.native_model_adapter import Unavailable, UnconfirmedTurn
from uif.stokowski_author_workspace_tools import bind_author_workspace_tools
from uif.stokowski_native_author_receipt import AuthorFileState, PreparedAuthorWorkspace


async def current():
    return None


class AuthorWorkspaceToolsTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "checkout"
        self.root.mkdir()
        self.src = self.root / "src"
        self.src.mkdir()
        self.file = self.src / "one.txt"
        self.file.write_bytes(b"a needle in a haystack\n")
        info = self.root.stat()
        self.prepared = PreparedAuthorWorkspace(
            self.root, (info.st_dev, info.st_ino), None, None, None, "base",
            (AuthorFileState("src/one.txt", "100644", "irrelevant-here", "irrelevant-here"),),
            100, True, True,
        )
        self.tools = bind_author_workspace_tools(self.prepared, assert_current=current)

    def test_edits_existing_approved_text_and_preserves_mode(self):
        self.file.chmod(0o755)

        async def edit():
            prior = await self.tools.read_text("src/one.txt")
            receipt = await self.tools.replace_text(
                "src/one.txt", expected_sha256=prior["sha256"], old="needle", new="pin"
            )
            after = await self.tools.read_text("src/one.txt")
            self.assertEqual(after, {**receipt, "text": "a pin in a haystack\n"})
            with self.assertRaises(Unavailable):
                await self.tools.replace_text(
                    "src/one.txt", expected_sha256=prior["sha256"], old="pin", new="needle"
                )

        run(edit())
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o755)
        self.assertEqual(list(self.src.iterdir()), [self.file])

    def test_no_alias_escape_or_ungranted_path(self):
        for invalid in ("src/ungranted.txt", "../one.txt", "/src/one.txt", "src/../src/one.txt"):
            with self.subTest(invalid=invalid), self.assertRaises(Unavailable):
                run(self.tools.read_text(invalid))
        for invalid in (".git/config", ".stokowski/report.json"):
            with self.subTest(invalid=invalid), self.assertRaises(Unavailable):
                bind_author_workspace_tools(
                    replace(self.prepared, preimage=(AuthorFileState(invalid, None, None, None),)),
                    assert_current=current,
                )

    def test_no_symlinks_or_hardlinks(self):
        import os

        target = self.base / "outside"
        target.write_text("do not read")
        self.file.unlink()
        self.file.symlink_to(target)
        with self.assertRaises(Unavailable):
            run(self.tools.read_text("src/one.txt"))
        self.file.unlink()
        os.link(target, self.file)
        with self.assertRaises(Unavailable):
            run(self.tools.read_text("src/one.txt"))
        self.file.unlink()
        self.src.rmdir()
        self.src.symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(Unavailable):
            run(self.tools.read_text("src/one.txt"))
        self.assertEqual(target.read_text(), "do not read")

    def test_revocation_before_publication_keeps_original(self):
        calls = 0

        async def assert_current():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise Unavailable("revoked")

        prior = run(self.tools.read_text("src/one.txt"))
        tools = bind_author_workspace_tools(self.prepared, assert_current=assert_current)
        with self.assertRaisesRegex(Unavailable, "revoked"):
            run(tools.replace_text("src/one.txt", expected_sha256=prior["sha256"], old="haystack", new="field"))
        self.assertEqual(self.file.read_text(), prior["text"])
        self.assertEqual(list(self.src.iterdir()), [self.file])

    def test_rejects_ambiguous_or_oversize_changes(self):
        self.file.write_text("ababa")
        prior = run(self.tools.read_text("src/one.txt"))
        for old, new in (("aba", "a"), ("bab", "a" * 100)):
            with self.subTest(old=old), self.assertRaises(Unavailable):
                run(self.tools.replace_text("src/one.txt", expected_sha256=prior["sha256"], old=old, new=new))
        self.assertEqual(self.file.read_text(), "ababa")

    def test_rejects_workspace_replacement_and_nonexclusive_binding(self):
        with self.assertRaises(Unavailable):
            bind_author_workspace_tools(replace(self.prepared, workspace_exclusive=False), assert_current=current)
        self.root.rename(self.base / "moved")
        self.src.mkdir(parents=True)
        self.file.write_text("replacement")
        with self.assertRaises(Unavailable):
            run(self.tools.read_text("src/one.txt"))

    def test_revocation_after_read_never_returns_bytes(self):
        calls = 0

        async def assert_current():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise Unavailable("revoked after read")

        tools = bind_author_workspace_tools(self.prepared, assert_current=assert_current)
        with self.assertRaisesRegex(Unavailable, "revoked after read"):
            run(tools.read_text("src/one.txt"))

    def test_revocation_after_publish_leaves_unconfirmed_original(self):
        calls = 0

        async def assert_current():
            nonlocal calls
            calls += 1
            if calls == 3:
                raise Unavailable("revoked after publish")

        prior = run(self.tools.read_text("src/one.txt"))
        tools = bind_author_workspace_tools(self.prepared, assert_current=assert_current)
        with self.assertRaises(UnconfirmedTurn):
            run(tools.replace_text("src/one.txt", expected_sha256=prior["sha256"],
                                   old="haystack", new="field"))
        self.assertEqual(self.file.read_text(), "a needle in a field\n")
        self.assertEqual(list(self.src.iterdir()), [self.file])
