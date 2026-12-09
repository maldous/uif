from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.account_admission import AccountUsageEvidence, FreeRoute, LIMIT_MILLINEURONS
from uif.stokowski_cloudflare.client import MODEL, MODEL_RESERVATIONS
from uif.stokowski_native_author_receipt import AuthorCaptureAuthority, encode_native_author_receipt
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.stokowski_workers_ai_author import WorkersAIAuthorEditor, WorkersAIWritableSender
from uif.stokowski_workers_ai_sender import RUNNER, WorkersAIReply, WorkersAIReservation, WorkersAISender


NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)
DEADLINE = NOW + timedelta(seconds=30)
DIRECT = FreeRoute("a" * 32, MODEL, None, "b" * 64)
ROUTE = ProviderRoute("workers-author", "cloudflare", RUNNER, MODEL, "c" * 64,
                      "d" * 64, "b" * 64, "e" * 64, "workspace", "project",
                      "maldous/uif", frozenset({"author"}))


class WorkersAIWritableSenderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git("init", "-q")
        (self.root / "approved.txt").write_text("before\n")
        self.git("add", "approved.txt")
        self.git("-c", "user.email=fixture@example.test", "-c", "user.name=Fixture", "commit", "-qm", "baseline")
        base = self.git("rev-parse", "HEAD").strip()
        stage = NativeStage("issue", "UIF-1388", "investigate", "author", 1, 0, "0" * 64,
                            "workspace-write", self.root)
        turn = TurnKey("issue", "investigate", 1, 0, "1" * 32, RUNNER, MODEL)
        details = self.root.stat()
        self.authority = AuthorCaptureAuthority(base, ("approved.txt",), turn.invocation, True, True,
                                               (details.st_dev, details.st_ino))
        self.call = ModelCall(turn, stage, "one bounded proposal", None, None, self.current)
        self.sent, self.applied = [], []
        self.reservation_exit_error = False
        self.withhold_headroom = False

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True)

    async def current(self):
        pass

    @asynccontextmanager
    async def reserve(self, request):
        async def send(original):
            self.sent.append(original)
            return WorkersAIReply(original, "bound-session", MODEL, "fixture proposal", 2)
        maximum = MODEL_RESERVATIONS[MODEL]
        evidence = AccountUsageEvidence(DIRECT, NOW.date().isoformat(), NOW, DEADLINE,
            LIMIT_MILLINEURONS - maximum if self.withhold_headroom else 0, 0, True, True)
        yield WorkersAIReservation(request, evidence, 0, maximum, send)
        if self.reservation_exit_error:
            raise Unavailable("reservation finalization failed after physical send")

    async def apply(self, prepared, result, current):
        await current()
        self.applied.append((prepared, result))
        (prepared.workspace / "approved.txt").write_text("after\n")

    def sender(self):
        return WorkersAIWritableSender(DIRECT, ROUTE, DEADLINE, self.authority, self.reserve,
                                       WorkersAIAuthorEditor(ROUTE, DIRECT, self.apply),
                                       1024, lambda: NOW)

    async def test_one_reserved_send_and_real_git_postimage(self):
        result = await self.sender()(self.call)
        self.assertEqual((len(self.sent), len(self.applied)), (1, 1))
        self.assertEqual((result.session_id, result.author_receipt.session_id), ("bound-session",) * 2)
        self.assertEqual([state.path for state in result.author_receipt.changed], ["approved.txt"])
        self.assertIn(b'"route_id":"workers-author"', encode_native_author_receipt(result.author_receipt))

    async def test_foreign_account_editor_and_plain_sender_refuse_writes(self):
        s = self.sender()
        with self.assertRaises(Unavailable):
            await replace(s, editor=replace(s.editor, direct_route=replace(DIRECT, account_id="f" * 32)))(self.call)
        with self.assertRaises(Unavailable):
            await WorkersAISender(DIRECT, "author", DEADLINE, self.reserve, lambda: NOW)(self.call)
        self.assertEqual((self.sent, self.applied), ([], []))

    async def test_cutoff_and_wrong_workspace_preclude_send(self):
        self.withhold_headroom = True
        with self.assertRaises(Unavailable):
            await self.sender()(self.call)
        with self.assertRaises(Unavailable):
            await replace(self.sender(), authority=replace(self.authority, workspace_directory=(0, 0)))(self.call)
        self.assertEqual((self.sent, self.applied), ([], []))

    async def test_cleanup_after_send_cannot_turn_into_no_start(self):
        self.reservation_exit_error = True
        with self.assertRaises(UnconfirmedTurn):
            await self.sender()(self.call)
        self.assertEqual((len(self.sent), len(self.applied)), (1, 0))

    async def test_editor_error_keeps_original_for_reconciliation(self):
        async def fail(*args):
            raise Unavailable("editor could not prove exact outcome")
        s = self.sender()
        with self.assertRaises(UnconfirmedTurn):
            await replace(s, editor=replace(s.editor, apply=fail))(self.call)
        self.assertEqual(len(self.sent), 1)

    async def test_owner_denies_reentrant_original_without_second_edit(self):
        open_original = set()

        @asynccontextmanager
        async def reserve_once(request):
            if request.turn in open_original:
                raise Unavailable("owner retained this original")
            open_original.add(request.turn)
            async with self.reserve(request) as reserved:
                yield reserved

        sender = replace(self.sender(), reserve=reserve_once)
        # Make the first outcome uncertain before any edit or receipt exists.
        self.reservation_exit_error = True
        with self.assertRaises(UnconfirmedTurn):
            await sender(self.call)
        with self.assertRaises(Unavailable):
            await sender(self.call)
        self.assertEqual((len(self.sent), len(self.applied)), (1, 0))
