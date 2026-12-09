from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from uif.handoff_store import digest
from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.account_admission import AccountUsageEvidence, FreeRoute, LIMIT_MILLINEURONS
from uif.stokowski_cloudflare.client import MODEL, MODEL_RESERVATIONS
from uif.stokowski_native_author_receipt import AuthorCaptureAuthority, encode_native_author_receipt
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.stokowski_workers_ai_author import (
    WorkersAIAuthorEditor, WorkersAIWritableSender, bind_workers_ai_text_editor,
)
from uif.stokowski_workers_ai_sender import RUNNER, WorkersAIReply, WorkersAIReservation, WorkersAISender


NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)
DEADLINE = NOW + timedelta(seconds=30)
DIRECT = FreeRoute("a" * 32, MODEL, None, "b" * 64)
ROUTE = ProviderRoute("workers-author", "cloudflare", RUNNER, MODEL, "c" * 64,
                      digest({"account_id": DIRECT.account_id}), "b" * 64, "e" * 64, "workspace", "project",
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
        self.proposal = "fixture proposal"

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True)

    async def current(self):
        pass

    @asynccontextmanager
    async def reserve(self, request):
        async def send(original):
            self.sent.append(original)
            return WorkersAIReply(original, "bound-session", MODEL, self.proposal, 2)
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

    async def exact_fixture_authority(self, call, capture, route, direct):
        return (call, capture, route, direct) == (self.call, self.authority, ROUTE, DIRECT)

    def sender(self):
        return WorkersAIWritableSender(DIRECT, ROUTE, DEADLINE, self.authority, self.reserve,
                                       WorkersAIAuthorEditor(ROUTE, DIRECT, self.apply),
                                       self.exact_fixture_authority, 1024, lambda: NOW)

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

    def edit_frame(self, **changes):
        return json.dumps({
            "schema": "uif.workers-ai-author-edit/1", "path": "approved.txt",
            "expected_sha256": sha256(b"before\n").hexdigest(),
            "old": "before", "new": "after", **changes,
        })

    async def test_bound_text_editor_applies_one_literal_change(self):
        self.proposal = self.edit_frame()
        result = await replace(self.sender(), editor=bind_workers_ai_text_editor(ROUTE, DIRECT))(self.call)
        self.assertEqual((self.root / "approved.txt").read_bytes(), b"after\n")
        self.assertEqual([state.path for state in result.author_receipt.changed], ["approved.txt"])

    async def test_malformed_edits_never_touch_source(self):
        invalid = (
            "plain prose", "```json\n" + self.edit_frame() + "\n```",
            self.edit_frame() + self.edit_frame(), "[" + self.edit_frame() + "]",
            self.edit_frame(extra="field"), self.edit_frame(path="../other"),
            self.edit_frame(expected_sha256="a" * 64), self.edit_frame(new="\ud800"),
            self.edit_frame(new="a\0b"), self.edit_frame(old="not-present"),
            self.edit_frame()[:-1] + ', "path": "approved.txt"}',
        )
        sender = replace(self.sender(), editor=bind_workers_ai_text_editor(ROUTE, DIRECT))
        for candidate in invalid:
            with self.subTest(candidate=candidate):
                self.proposal = candidate
                with self.assertRaises(UnconfirmedTurn):
                    await sender(self.call)
                self.assertEqual((self.root / "approved.txt").read_bytes(), b"before\n")
                self.assertEqual(self.git("status", "--porcelain"), "")
                self.assertEqual(len(self.sent), 1)
                self.sent.clear()

    async def test_correlated_edit_refuses_unapproved_existing_file(self):
        (self.root / "other.txt").write_text("before\n")
        self.git("add", "other.txt")
        self.git("-c", "user.email=fixture@example.test", "-c", "user.name=Fixture", "commit", "-qm", "other file")
        self.authority = replace(self.authority, source_base_commit=self.git("rev-parse", "HEAD").strip())
        self.proposal = self.edit_frame(path="other.txt")
        sender = replace(self.sender(), editor=bind_workers_ai_text_editor(ROUTE, DIRECT))
        with self.assertRaises(UnconfirmedTurn):
            await sender(self.call)
        self.assertEqual((self.root / "other.txt").read_bytes(), b"before\n")
        self.assertEqual(self.git("status", "--porcelain"), "")

    async def test_matching_editor_declaration_cannot_substitute_account(self):
        impostor = replace(DIRECT, account_id="9" * 32)
        sender = self.sender()
        with self.assertRaises(ValueError):
            bind_workers_ai_text_editor(ROUTE, impostor)
        with self.assertRaises(Unavailable):
            await replace(sender, route=impostor, editor=replace(sender.editor, direct_route=impostor))(self.call)
        false_selected_route = replace(ROUTE, account_sha256=digest({"account_id": impostor.account_id}))
        with self.assertRaises(Unavailable):
            await replace(sender, selected=false_selected_route,
                          editor=replace(sender.editor, route=false_selected_route))(self.call)
        self.assertEqual((self.sent, self.applied), ([], []))

    async def test_site_authority_denial_cannot_reserve_or_edit(self):
        async def denied(*args):
            return False
        with self.assertRaises(Unavailable):
            await replace(self.sender(), assert_authority=denied)(self.call)
        with self.assertRaises(Unavailable):
            await replace(self.sender(), assert_authority=None)(self.call)
        self.assertEqual((self.sent, self.applied), ([], []))

    async def test_lost_grant_after_physical_send_prevents_edit(self):
        async def lost(*args):
            return not self.sent
        with self.assertRaises(UnconfirmedTurn):
            await replace(self.sender(), assert_authority=lost)(self.call)
        self.assertEqual((len(self.sent), self.applied), (1, []))
