"""Exercise the local patch boundary against a disposable Git remote."""
from contextlib import chdir
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

commands = runpy.run_path(str(Path(__file__).resolve().parents[2] / "tools/delivery/local/opencode"))
scope = commands["patch_scope"]
commit = commands["commit_patch"]
git = commands["git"]


class ScopedPatchTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = root / "source"
        self.work = root / "TEST-1"
        git("init", "-q", "-b", "develop", str(self.source))
        with chdir(self.source):
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            Path("example.md").write_text("before\n")
            git("add", "example.md")
            git("commit", "-qm", "base")
        git("clone", "-q", str(self.source), str(self.work))
        self.enterContext(chdir(self.work))
        git("config", "user.name", "Test")
        git("config", "user.email", "test@example.invalid")
        git("switch", "-qc", "itervox/test-1")
        self.base = git("rev-parse", "HEAD")
        git("config", "uif.TEST-1.path", "example.md")
        git("config", "uif.TEST-1.branch", "itervox/test-1")
        git("config", "uif.TEST-1.base", self.base)
        git("config", "uif.TEST-1.origin", str(self.source))
        self.scope = scope(self.work)

    def test_one_commit_no_replay_or_push(self):
        Path("example.md").write_text("after\n")
        commit(self.work, self.scope)
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)
        self.assertEqual(git("rev-list", "--count", self.base + "..HEAD"), "1")
        self.assertEqual(git("ls-remote", "--heads", "origin", "itervox/test-1"), "")

    def test_reject_no_change_or_format_loss(self):
        for value in ("before\n", "after", "\n", "changed\0\n"):
            Path("example.md").write_text(value)
            with self.assertRaises(SystemExit):
                commit(self.work, self.scope)
            self.assertEqual(git("rev-parse", "HEAD"), self.base)

    def test_refuse_extra_file(self):
        Path("example.md").write_text("after\n")
        Path("unexpected").touch()
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)

    def test_revoked_scope(self):
        git("config", "--unset", "uif.TEST-1.path")
        with self.assertRaises(subprocess.CalledProcessError):
            commit(self.work, self.scope)

    def test_changed_base(self):
        with chdir(self.source):
            git("commit", "-q", "--allow-empty", "-m", "concurrent change")
        with self.assertRaises(SystemExit):
            scope(self.work)

    def test_private_push_destination(self):
        from unittest.mock import patch

        destination = commands["push_destination"]
        origin = "https://github.com/maldous/uif.git"
        root = self.work.parent
        stage = root / "outgoing.git"
        with patch.dict(destination.__globals__, ROOT=root):
            self.assertEqual(destination(str(self.source)), str(self.source))
            git("init", "-q", "--bare", str(stage))
            stage.chmod(0o700)
            self.assertEqual(destination(origin), str(stage))
            with self.assertRaises(SystemExit):
                destination("https://github.com/other/uif.git")
            with patch("os.getuid", return_value=stage.stat().st_uid + 1):
                with self.assertRaises(SystemExit):
                    destination(origin)
            stage.chmod(0o750)
            with self.assertRaises(SystemExit):
                destination(origin)
            stage.chmod(0o700)
            git("--git-dir", str(stage), "config", "core.bare", "false")
            with self.assertRaises(SystemExit):
                destination(origin)
            git("--git-dir", str(stage), "config", "core.bare", "true")
            moved = stage.rename(root / "moved.git")
            stage.symlink_to(moved, target_is_directory=True)
            with self.assertRaises(SystemExit):
                destination(origin)

    def test_different_push_destination(self):
        git("remote", "set-url", "--push", "origin", "file:///unexpected")
        with self.assertRaises(SystemExit):
            scope(self.work)

    def test_directory_named_like_document(self):
        git("config", "uif.TEST-1.path", "container.md")
        Path("container.md").mkdir()
        with self.assertRaises(SystemExit):
            scope(self.work)


class StreamTest(unittest.TestCase):
    def test_only_complete_success(self):
        import io
        import json
        from unittest.mock import patch

        done = dict(type="step_finish", sessionID="s", part={"reason": "stop"})
        start = dict(type="step_start", sessionID="s")
        error = dict(type="error", sessionID="s")
        for events, expected in (([start, done], True), ([start], False),
                                 ([error, done], False), ([], False),
                                 ([start, dict(done, sessionID="b")], False),
                                 ([done, error], False)):
            lines = [json.dumps(event).encode() for event in events]
            with patch("sys.stdout", io.TextIOWrapper(io.BytesIO())):
                self.assertEqual(commands["finished"](lines), expected)
