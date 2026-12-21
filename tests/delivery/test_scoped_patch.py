"""Exercise the local patch boundary against a disposable Git remote."""
from contextlib import chdir
from pathlib import Path
import runpy
from unittest.mock import patch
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
        self.work = root / "UIF-1"
        git("init", "-q", "-b", "develop", str(self.source))
        with chdir(self.source):
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            Path("docs").mkdir()
            Path("docs/example.md").write_text("before\n")
            Path("src/uif").mkdir(parents=True)
            Path("tests").mkdir()
            Path("src/uif/example.py").write_text("value = 1\n")
            Path("tests/test_example.py").write_text("assert value == 1\n")
            git("add", "docs/example.md", "src", "tests")
            git("commit", "-qm", "base")
        git("clone", "-q", str(self.source), str(self.work))
        self.enterContext(chdir(self.work))
        git("config", "user.name", "Test")
        git("config", "user.email", "test@example.invalid")
        git("switch", "-qc", "feature/uif-1-edit")
        self.base = git("rev-parse", "HEAD")
        # Keep all Git operations on the fixture, presenting the expected fetch URL.
        def local_git(*args):
            if args == ("remote", "get-url", "--all", "origin"):
                return "https://github.com/maldous/uif.git"
            if args[0] == "fetch" and args[-2] == "https://github.com/maldous/uif.git":
                return git(*args[:-2], "origin", args[-1])
            return git(*args)

        self.enterContext(patch.dict(scope.__globals__, git=local_git,
                                     push_destination=lambda origin: str(self.source)))
        self.scope = scope(self.work)

    def test_quota_retry_only_accepts_original_unpublished_edits_once(self):
        import io
        import json

        prepare = commands["retry_input"]
        marker = self.source.parent / "workspace.quota"
        task = b"UIF-RETRY 11111111-1111-4111-8111-111111111111 UIF-1 revision feature/uif-1-edit 0\nEdit"
        retry = task.replace(b" 0\n", b" 1\n")
        body, record = prepare(self.work, self.scope, marker, task, False)
        self.assertEqual(body, b"Edit")
        Path("docs/example.md").write_text("partial\n")
        extra = Path("docs/notes.md")
        extra.write_text("new\n")
        quota = []
        events = [dict(type="step_start"), dict(type="error", error=dict(type="provider.quota", status=429))]
        with patch("sys.stdout", io.TextIOWrapper(io.BytesIO())):
            lines = [json.dumps(dict(event, sessionID="ses_original")).encode() for event in events]
            self.assertFalse(commands["finished"](lines, quota=quota))
        record(*quota)
        self.assertEqual(git("rev-parse", "HEAD"), self.base)
        self.assertEqual(git("diff", "--cached", "--name-only"), "")
        for other in (task, retry.replace(b"Edit", b"Other"), retry.replace(b"revision", b"changed")):
            with self.assertRaises(SystemExit):
                prepare(self.work, self.scope, marker, other, False)
        extra.write_text("changed\n")
        with self.assertRaises(SystemExit):
            prepare(self.work, self.scope, marker, retry, False)
        extra.write_text("new\n")
        self.assertEqual(prepare(self.work, self.scope, marker, retry, False)[0], body)
        with self.assertRaises(SystemExit):
            prepare(self.work, self.scope, marker, retry, False)
        Path("docs/example.md").write_text("complete\n")
        commit(self.work, self.scope)
        self.assertEqual(git("rev-parse", "HEAD^"), self.base)
        self.assertEqual(git("show", "HEAD:docs/notes.md"), "new")

    def test_one_commit_no_replay_or_push(self):
        Path("docs/example.md").write_text("after\n")
        commit(self.work, self.scope)
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)
        self.assertEqual(git("rev-list", "--count", self.base + "..HEAD"), "1")
        self.assertEqual(git("ls-remote", "--heads", "origin", "feature/uif-1-edit"), "")

    def test_related_source_and_test_in_one_private_commit(self):
        Path("src/uif/example.py").write_text("value = 2\n")
        Path("tests/test_example.py").write_text("assert value == 2\n")
        commit(self.work, self.scope)
        self.assertEqual(git("rev-parse", "HEAD^"), self.base)
        self.assertEqual(git("show", "HEAD:src/uif/example.py"), "value = 2")
        self.assertEqual(git("show", "HEAD:tests/test_example.py"), "assert value == 2")
        self.assertEqual(git("ls-remote", "--heads", "origin", "feature/uif-1-edit"), "")

    def test_mode_change_keeps_whole_patch_uncommitted(self):
        Path("src/uif/example.py").chmod(0o755)
        Path("tests/test_example.py").write_text("assert value == 3\n")
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)
        self.assertEqual(git("rev-parse", "HEAD"), self.base)

    def test_clean_report_leaves_no_commit_or_stage(self):
        commit(self.work, self.scope)
        self.assertEqual(git("rev-parse", "HEAD"), self.base)
        self.assertEqual(git("ls-remote", "--heads", "origin", self.scope[1]), "")
        git("push", "-q", "origin", self.scope[1])
        with self.assertRaisesRegex(SystemExit, "existing staged branch"):
            commit(self.work, self.scope)

    def test_add_delete_and_modify_ordinary_text(self):
        Path("docs/example.md").unlink()
        Path("src/uif/new module.v2.ts").write_text("export const value = 3;")
        Path("tests/fixture.json").write_text("{}\n")
        Path("src/uif/example.py").write_text("value = 3")
        commit(self.work, self.scope)
        self.assertEqual(git("log", "-1", "--format=%s"), "UIF-1 Update related files")
        self.assertEqual(git("show", "HEAD:src/uif/new module.v2.ts"), "export const value = 3;")
        self.assertEqual(git("show", "HEAD:tests/fixture.json"), "{}")
        self.assertEqual(git("ls-tree", "HEAD", "--", "docs/example.md"), "")
        self.assertEqual(git("status", "--porcelain"), "")

    def test_resume_amends_only_private_tip(self):
        Path("docs/example.md").write_text("one\n")
        commit(self.work, self.scope)
        first = git("rev-parse", "HEAD")
        with self.assertRaises(SystemExit):
            scope(self.work)
        active = scope(self.work, resume=True)
        commit(self.work, active)
        self.assertEqual(git("rev-parse", "HEAD"), first)
        Path("tests/second.txt").write_text("two\n")
        commit(self.work, active)
        self.assertEqual(git("rev-parse", "HEAD^"), self.base)
        self.assertEqual(git("show", "HEAD:docs/example.md"), "one")
        self.assertEqual(git("show", "HEAD:tests/second.txt"), "two")
        with self.assertRaises(SystemExit):
            commit(self.work, active)
        git("push", "-q", "origin", self.scope[1])
        with self.assertRaisesRegex(SystemExit, "existing staged branch"):
            scope(self.work, resume=True)

    def test_resume_refuses_foreign_tip(self):
        Path("docs/example.md").write_text("one\n")
        git("commit", "-qam", "unrelated work")
        with self.assertRaises(SystemExit):
            scope(self.work, resume=True)
        git("commit", "--amend", "-qm", "UIF-1 Update related files",
            "--author", "Other <other@example.invalid>")
        with self.assertRaises(SystemExit):
            scope(self.work, resume=True)

    def test_resume_keeps_parent_across_disjoint_merge(self):
        Path("docs/example.md").write_text("one\n")
        commit(self.work, self.scope)
        with chdir(self.source):
            Path("tests/test_example.py").write_text("assert value > 0\n")
            git("commit", "-qam", "concurrent change")
        active = scope(self.work, resume=True)
        self.assertEqual(active[0], self.base)
        Path("docs/example.md").write_text("corrected\n")
        commit(self.work, active)
        self.assertEqual(git("rev-parse", "HEAD^"), self.base)

    def test_resume_refuses_new_overlap_before_amendment(self):
        Path("docs/example.md").write_text("one\n")
        commit(self.work, self.scope)
        active = scope(self.work, resume=True)
        with chdir(self.source):
            Path("tests/test_example.py").write_text("assert value > 0\n")
            git("commit", "-qam", "concurrent test change")
        pending = Path("tests/test_example.py")
        pending.write_text("assert value != 0\n")
        with self.assertRaisesRegex(SystemExit, "overlapping changes"):
            commit(self.work, active)
        self.assertEqual(git("rev-parse", "HEAD"), active[3])
        self.assertEqual(git("rev-parse", "HEAD^"), self.base)
        self.assertEqual(git("diff", "--cached", "--name-only"), "")
        self.assertEqual(pending.read_text(), "assert value != 0\n")

    def test_resume_refuses_changed_upstream(self):
        Path("docs/example.md").write_text("one\n")
        commit(self.work, self.scope)
        with chdir(self.source):
            Path("docs/example.md").write_text("other edit\n")
            git("commit", "-qam", "overlapping change")
        with self.assertRaises(SystemExit):
            scope(self.work, resume=True)

    def test_resume_refuses_published_tip_even_without_private_stage(self):
        Path("docs/example.md").write_text("one\n")
        commit(self.work, self.scope)
        git("push", "-q", "origin", self.scope[1])
        stage = self.work.parent / "private.git"
        git("init", "-q", "--bare", str(stage))
        git("remote", "set-url", "--push", "origin", str(stage))
        with patch.dict(scope.__globals__, push_destination=lambda origin: str(stage)):
            with self.assertRaisesRegex(SystemExit, "published branch"):
                scope(self.work, resume=True)

    def test_resume_checks_entire_tree(self):
        Path("outside.md").write_text("outside\n")
        git("add", "outside.md")
        git("commit", "-qm", "UIF-1 Update related files")
        with self.assertRaisesRegex(SystemExit, "out-of-scope path"):
            scope(self.work, resume=True)

    def test_reject_sensitive_paths(self):
        for name in ("tests/.env", "docs/AGENTS.md", "src/uif/private.key",
                     "tests/credentials.json", "docs/bad\nname"):
            with self.subTest(name=name):
                path = Path(name)
                path.write_text("example\n")
                with self.assertRaises(SystemExit):
                    commit(self.work, self.scope)
                path.unlink()
        self.assertEqual(git("rev-parse", "HEAD"), self.base)

    def test_reject_binary(self):
        Path("docs/example.md").write_bytes(b"changed\0\n")
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)
        self.assertEqual(git("rev-parse", "HEAD"), self.base)

    def test_refuse_extra_file(self):
        Path("docs/example.md").write_text("after\n")
        Path("unexpected").touch()
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)

    def test_wrong_issue_branch(self):
        git("switch", "-qc", "feature/uif-10-edit")
        with self.assertRaises(SystemExit):
            scope(self.work)

    def test_changed_base(self):
        with chdir(self.source):
            git("commit", "-q", "--allow-empty", "-m", "concurrent change")
        with self.assertRaises(SystemExit):
            scope(self.work)

    def test_private_push_destination(self):
        destination = commands["push_destination"]
        origin = "https://github.com/maldous/uif.git"
        root = self.work.parent
        stage = root / "outgoing.git"
        with patch.dict(destination.__globals__, ROOT=root):
            with self.assertRaises(SystemExit):
                destination(str(self.source))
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

    def test_outside_docs(self):
        Path("other.md").write_text("other\n")
        with self.assertRaises(SystemExit):
            commit(self.work, self.scope)


class StreamTest(unittest.TestCase):
    def test_only_generated_handoff_is_adapted(self):
        adapt = commands["managed_prompt"]
        issue = b"Preserve this quote: Commit your work on the issue branch and end the run;"
        prefix = issue + b"\n\n## Operator Reply Channel\n\nKeep the operator channel."
        context = """

## Run Context

- run.timestamp: `2026-12-20T20-22-28.740Z`
- run.handoff_path: `.itervox/handoff/2026-12-20T20-22-28.740Z_agent.md`
- run.decisions_path: `.itervox/handoff/2026-12-20T20-22-28.740Z_agent.decisions.tsv`

Write your deliverable Markdown to `run.handoff_path` before exiting.
It will be visible to every subsequent agent on this branch as a prior handoff.

Log each significant decision as you make it: append one line to `run.decisions_path`
with four tab-separated fields — time (RFC 3339), the decision, why, and the alternative
you considered. Operators read these as the run's decision timeline.

## Publishing (patches only)

Do not run `git push`. Commit your work on the issue branch and end the run;""".encode()
        suffix = b"\n\n## Rules\n" + issue
        original = prefix + context + suffix
        result = adapt(original)
        self.assertTrue(result.startswith(prefix) and result.endswith(suffix))
        self.assertIn(b"Do not run `git push`.", result)
        self.assertIn(b"final text", result)
        self.assertNotIn(b".itervox/handoff", result)
        self.assertEqual(result.count(b"Commit your work"), 2)
        changed = original.replace(b"you considered.", b"you considered. Preserve this hold.")
        self.assertEqual(adapt(changed), changed)
        self.assertEqual(adapt(context), context)

    def test_resume_requires_requested_session(self):
        import io
        from unittest.mock import patch

        line = b'{"type":"step_finish","sessionID":"ses_original","part":{"reason":"stop"}}'
        with patch("sys.stdout", io.TextIOWrapper(io.BytesIO())) as output:
            self.assertFalse(commands["finished"]([line], "ses_other"))
            self.assertEqual(output.buffer.getvalue(), b"")
            self.assertTrue(commands["finished"]([line], "ses_original"))
            self.assertEqual(output.buffer.getvalue(), line)

    def test_only_complete_success(self):
        import io
        import json
        from unittest.mock import patch

        done = dict(type="step_finish", sessionID="s", part={"reason": "stop"})
        start = dict(type="step_start", sessionID="s")
        error = dict(type="error", sessionID="s")
        retry = dict(type="retry", sessionID="s", attempt=2, error={"type": "provider.rate-limit"})
        missed = dict(type="tool_use", sessionID="s", part={"state": {"status": "error"}})
        for events, expected in (([start, done], True), ([start], False),
                                 ([start, retry, done], True), ([start, retry], False),
                                 ([start, missed, start, done], True), ([start, missed], False),
                                 ([error, done], False), ([], False),
                                 ([start, dict(done, sessionID="b")], False),
                                 ([done, error], False)):
            lines = [json.dumps(event).encode() for event in events]
            with patch("sys.stdout", io.TextIOWrapper(io.BytesIO())):
                self.assertEqual(commands["finished"](lines), expected)
