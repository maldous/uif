"""Exact-byte preservation guards for the one-time UIF-93 native recovery."""

import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch


try:
    from uif import stokowski_native_uif93_recovery as recovery
except ImportError:
    recovery = None


@unittest.skipIf(recovery is None, "UIF-93 recovery module not installed")
class PreserveBindingTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.state = Path(temporary.name) / ".stokowski"
        self.state.mkdir()
        self.payload = b'{"synthetic":"retained review binding"}\n'
        self.digest = hashlib.sha256(self.payload).hexdigest()
        def read_regular(name, *, dir_fd, max_bytes, expected_sha256):
            descriptor = os.open(name, os.O_RDONLY, dir_fd=dir_fd)
            try:
                value = os.read(descriptor, max_bytes + 1)
            finally:
                os.close(descriptor)
            if len(value) > max_bytes or hashlib.sha256(value).hexdigest() != expected_sha256:
                raise ValueError("synthetic pinned bytes differ")
            return value
        self.publication = SimpleNamespace(
            BINDING=Path("review-binding.json"),
            _EVIDENCE_FILE_LIMIT=8192,
            _read_regular_bytes=read_regular,
        )
        self.archive = "uif93-run12-review-binding.json"

    def preserve(self):
        descriptor = os.open(self.state, os.O_RDONLY | os.O_DIRECTORY)
        try:
            return recovery._preserve_binding(self.publication, descriptor)
        finally:
            os.close(descriptor)

    def pinned(self):
        return patch.multiple(recovery, BINDING_SHA256=self.digest, ARCHIVE_NAME=self.archive)

    def test_preserves_exact_bytes_then_removes_active_binding_once(self):
        (self.state / self.publication.BINDING).write_bytes(self.payload)
        with self.pinned():
            self.assertTrue(self.preserve())
            self.assertFalse((self.state / self.publication.BINDING).exists())
            self.assertEqual((self.state / self.archive).read_bytes(), self.payload)
            self.assertFalse(self.preserve(), "a matching retained archive is idempotent")

    def test_refuses_pin_mismatch_without_touching_active_or_archive(self):
        active = self.state / self.publication.BINDING
        active.write_bytes(b"wrong retained binding\n")
        with self.pinned():
            with self.assertRaises(ValueError):
                self.preserve()
        self.assertEqual(active.read_bytes(), b"wrong retained binding\n")
        self.assertFalse((self.state / self.archive).exists())

    def test_refuses_old_archive_mismatch_without_removing_active_binding(self):
        active = self.state / self.publication.BINDING
        active.write_bytes(self.payload)
        (self.state / self.archive).write_bytes(b"different archived binding\n")
        with self.pinned():
            with self.assertRaises(ValueError):
                self.preserve()
        self.assertEqual(active.read_bytes(), self.payload)
        self.assertEqual((self.state / self.archive).read_bytes(), b"different archived binding\n")

    def test_refuses_matching_but_separately_created_active_archive_collision(self):
        active = self.state / self.publication.BINDING
        active.write_bytes(self.payload)
        (self.state / self.archive).write_bytes(self.payload)
        with self.pinned():
            with self.assertRaises(RuntimeError):
                self.preserve()
        self.assertEqual(active.read_bytes(), self.payload)
        self.assertEqual((self.state / self.archive).read_bytes(), self.payload)

    def test_missing_active_requires_the_exact_prior_archive(self):
        with self.pinned():
            with self.assertRaises(FileNotFoundError):
                self.preserve()
        (self.state / self.archive).write_bytes(self.payload)
        with self.pinned():
            self.assertFalse(self.preserve())


class NativeRecoveryEligibilityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.state = self.workspace / ".stokowski"
        self.state.mkdir()
        self.issue = SimpleNamespace(id="synthetic-uif93", identifier="UIF-93", title="fixture",
                                     description=None, labels=[], state="In Progress", blocked_by=[])
        self.attempt = SimpleNamespace(issue_id=self.issue.id, state_name="investigate",
                                       workspace_path=str(self.workspace), session_id=None)
        self.binding = b'{"kind":"source-free","fixture":true}\n'
        self.source = json.dumps({
            "phase": "selected", "run": 15, "issue_id": self.issue.id,
            "scope_sha256": "scope", "selection": {
                "repo": "maldous/offmenu", "ref": "refs/heads/develop", "commit": "b" * 40},
            "human_context_sha256": "context",
        }).encode()
        self.settlement = b'{"fixture":"settlement"}\n'
        (self.state / "review-binding.json").write_bytes(self.binding)
        (self.state / "working-source.json").write_bytes(self.source)
        (self.state / "settlement.json").write_bytes(self.settlement)

        class FixtureOrchestrator:
            async def _prepare_working_source(owner, path, issue, comments):
                owner.native_calls += 1
                return "native-result"

        self.owner = FixtureOrchestrator()
        self.owner.project_name = "OffMenu"
        self.owner.native_calls = 0
        self.owner.running = {self.issue.id: self.attempt}
        self.owner._tasks = {}
        self.owner._issue_current_state = {self.issue.id: "investigate"}
        self.owner._issue_state_runs = {self.issue.id: 15}
        self.owner.claimed = {self.issue.id}
        self.owner._slot_held = {self.issue.id}
        self.owner._pending_gates = set()
        self.owner.pool = None
        self.owner.cfg = SimpleNamespace(delivery={"repo": "maldous/offmenu"},
                                         linear_states=SimpleNamespace(active="In Progress"))
        self.owner.cfg.terminal_linear_states = lambda: ["Done"]
        self.owner._publication_current_issue = AsyncMock(return_value=self.issue)
        self.comments = [
            {"id": "state", "body": "state", "createdAt": "1"},
            {"id": "review", "body": "<!-- stokowski:report --> invocation request\n> ## 🔄 Request changes\n", "createdAt": "2"},
            {"id": "source", "body": "source", "createdAt": "3"},
        ]
        self.owner._publication_comments = AsyncMock(return_value=self.comments)
        self.orchestrator = SimpleNamespace(Orchestrator=FixtureOrchestrator,
                                            state_key=lambda value: value.lower())
        def read_regular(name, *, dir_fd, max_bytes, expected_sha256):
            descriptor = os.open(name, os.O_RDONLY, dir_fd=dir_fd)
            try:
                value = os.read(descriptor, max_bytes + 1)
            finally:
                os.close(descriptor)
            if hashlib.sha256(value).hexdigest() != expected_sha256:
                raise ValueError("pinned bytes differ")
            return value
        self.publication = SimpleNamespace(
            BINDING=Path("review-binding.json"), WORKING_SOURCE=Path("working-source.json"),
            RECORD=Path("publication.json"), _EVIDENCE_FILE_LIMIT=8192,
            _read_regular_bytes=read_regular, _open_scoped_directory=lambda path, _: os.open(path / ".stokowski", os.O_RDONLY | os.O_DIRECTORY),
            scope=Mock(return_value="scope"), human_context=Mock(return_value="context"),
            working_source_readback=Mock(return_value="source"),
            _read_working_source=Mock(return_value=json.loads(self.source)),
            INTENT_MARKER="<!-- intent -->",
            git=Mock(side_effect=self.git),
        )
        self.pins = dict(WORKSPACE=self.workspace, ISSUE_ID=self.issue.id, RUN=15,
                         SCOPE_SHA256="scope", SOURCE_SHA256=hashlib.sha256(self.source).hexdigest(),
                         SETTLEMENT_SHA256=hashlib.sha256(self.settlement).hexdigest(),
                         BINDING_SHA256=hashlib.sha256(self.binding).hexdigest(), ARCHIVE_NAME="archive.json",
                         STATE_COMMENT="state", REVIEW_COMMENT="review", SOURCE_COMMENT="source",
                         REVIEW_INVOCATION="invocation", PRIOR_HEAD="a" * 40,
                         STATE_COMMENT_SHA256=hashlib.sha256(b"state").hexdigest(),
                         REVIEW_COMMENT_SHA256=hashlib.sha256(self.comments[1]["body"].encode()).hexdigest(),
                         REPOSITORY="maldous/offmenu",
                         SELECTION={"repo":"maldous/offmenu", "ref":"refs/heads/develop", "commit":"b" * 40})
        self.parse_tracking = Mock(side_effect=lambda rows: (
            {"type":"state", "state":"investigate", "run":15, "workflow":"default"}
            if rows and rows[0].get("id") == "state" else {}))
        self.active = patch.multiple(recovery, **self.pins)
        self.active.start()
        self.addCleanup(self.active.stop)
        recovery.install_uif93_recovery(self.orchestrator, self.publication, self.parse_tracking)

    def git(self, path, *args):
        self.assertEqual(path, self.workspace)
        return {("remote", "get-url", "--all", "origin"): "https://github.com/maldous/offmenu.git",
                ("branch", "--show-current"): "develop", ("rev-parse", "HEAD^{commit}"): "a" * 40,
                ("status", "--porcelain", "--untracked-files=all", "--", ".", ":!.stokowski"): ""}[args]

    async def prepare(self):
        self.owner._tasks[self.issue.id] = __import__("asyncio").current_task()
        return await self.owner._prepare_working_source(self.workspace, self.issue, self.comments)

    async def test_exact_current_custody_preserves_before_native_prepare_once(self):
        self.assertEqual(await self.prepare(), "native-result")
        self.assertFalse((self.state / "review-binding.json").exists())
        self.assertEqual((self.state / "archive.json").read_bytes(), self.binding)
        self.assertEqual(await self.prepare(), "native-result")
        self.assertEqual((self.state / "archive.json").read_bytes(), self.binding)

    async def test_wrong_run_transparently_delegates_and_preserves_active_bytes(self):
        self.owner._tasks[self.issue.id] = __import__("asyncio").current_task()
        self.owner._issue_state_runs[self.issue.id] = 14
        self.assertEqual(await self.owner._prepare_working_source(self.workspace, self.issue, self.comments), "native-result")
        self.assertEqual(self.owner.native_calls, 1)
        self.assertEqual((self.state / "review-binding.json").read_bytes(), self.binding)
        self.assertFalse((self.state / "archive.json").exists())

    async def test_wrong_exact_run_custody_holds_without_delegating(self):
        self.owner._tasks[self.issue.id] = __import__("asyncio").current_task()
        self.owner.claimed.clear()
        with self.assertRaisesRegex(RuntimeError, "custody requires reconciliation"):
            await self.owner._prepare_working_source(self.workspace, self.issue, self.comments)
        self.assertEqual(self.owner.native_calls, 0)
        self.assertEqual((self.state / "review-binding.json").read_bytes(), self.binding)

    async def test_newer_byte_identical_tracking_comment_holds_without_detaching(self):
        self.comments.append({"id":"newer", "body":"state", "createdAt":"4"})
        self.owner._tasks[self.issue.id] = __import__("asyncio").current_task()
        self.parse_tracking.side_effect = lambda rows: (
            {"type":"state", "state":"investigate", "run":15, "workflow":"default"}
            if rows and rows[0].get("id") in {"state", "newer"} else {})
        with self.assertRaisesRegex(RuntimeError, "Linear tracking or custody"):
            await self.owner._prepare_working_source(self.workspace, self.issue, self.comments)
        self.assertEqual(self.owner.native_calls, 0)
        self.assertEqual((self.state / "review-binding.json").read_bytes(), self.binding)

    async def test_archive_only_bad_active_readback_holds_without_delegating(self):
        await self.prepare()
        self.publication.working_source_readback.return_value = "other-source"
        with self.assertRaisesRegex(RuntimeError, "workspace or working source"):
            await self.prepare()
        self.assertEqual(self.owner.native_calls, 1)
        self.assertFalse((self.state / "review-binding.json").exists())
        self.assertEqual((self.state / "archive.json").read_bytes(), self.binding)

