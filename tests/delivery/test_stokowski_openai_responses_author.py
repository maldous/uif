from asyncio import run
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from subprocess import check_output
from tempfile import TemporaryDirectory
from unittest import TestCase

from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.openai_quota_admission import ApiCreditEvidence, ApiRoute
from uif.provider_pool import ProviderRoute
from uif.stokowski_native_author_receipt import AuthorCaptureAuthority
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.stokowski_openai_responses_author import OpenAIResponsesAuthorSender, ResponsesAuthorReservation
from uif.stokowski_openai_responses_sender import ResponsesReply, ResponsesReservation


class ResponsesAuthorTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.file = self.root / "source.txt"
        self.file.write_text("one task\n")
        self.git("init", "-q")
        self.git("add", "source.txt")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
        head = self.git("rev-parse", "HEAD").strip()
        info = self.root.stat()
        self.stage = NativeStage(
            "fixture", "UIF-1389", "investigate", "author", 1, 0, "a" * 64, "workspace-write", self.root,
        )
        epoch = "b" * 64
        self.route = ProviderRoute(
            "fixture-openai", "openai-responses", "responses", "fixture-model", "c" * 64, "d" * 64, epoch, "e" * 64,
            "workspace", "project", "maldous/uif", frozenset({"author"}),
        )
        turn = TurnKey("fixture", "investigate", 1, 0, "a" * 32, "responses", self.route.model)
        self.grant = AuthorCaptureAuthority(
            head, ("source.txt",), turn.invocation, True, True, (info.st_dev, info.st_ino),
        )
        self.instant = datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc)
        self.api = ApiRoute("fixture-org", "fixture-project", epoch, self.route.model, "responses.create")
        self.credit = ApiCreditEvidence(
            self.api, self.instant, self.instant + timedelta(seconds=60), self.instant + timedelta(days=1),
            1000, 750, True, True, True,
        )
        self.call = ModelCall(turn, self.stage, "Change one to two.", None, None, self.current)
        self.sends = []
        self.reserves = 0
        self.sender = OpenAIResponsesAuthorSender(
            self.route, self.api, "source.txt", self.instant + timedelta(seconds=30),
            100, self.authority, self.reserve, lambda: self.instant,
        )

    def git(self, *args):
        return check_output(("git", "-C", str(self.root), *args), text=True)

    async def current(self):
        pass

    async def authority(self, call):
        return self.grant

    @asynccontextmanager
    async def reserve(self, request):
        self.reserves += 1
        yield ResponsesAuthorReservation(self.route, self.transport(request))

    def transport(self, request):
        return ResponsesReservation(request, self.credit, "new", 0, 10, self.send)

    async def send(self, request):
        self.sends.append(request)
        return self.reply(request)

    def reply(self, request):
        return ResponsesReply(request, 200, json.dumps({
            "object": "response", "id": "resp_fixture", "model": self.route.model, "status": "completed",
            "usage": {"output_tokens": 20}, "output": [{"type": "reasoning"}, {
                "type": "function_call", "name": "replace_approved_text", "status": "completed",
                "call_id": "call_fixture", "arguments": '{"old":"one","new":"two"}',
            }],
        }).encode())

    def test_exact_author_edit_and_native_receipt(self):
        result = run(self.sender(self.call))
        self.assertEqual(self.file.read_text(), "two task\n")
        self.assertEqual(result.session_id, "resp_fixture")
        self.assertEqual(result.author_receipt.changed[0].path, "source.txt")
        self.assertEqual(len(self.sends), 1)
        body = json.loads(self.sends[0].body)
        self.assertIs(body["store"], False)
        self.assertIs(body["parallel_tool_calls"], False)
        self.assertEqual(body["tool_choice"], {"type": "function", "name": "replace_approved_text"})
        self.assertEqual(json.loads(body["input"])["source"], "one task\n")

    def test_wrong_bound_route_and_read_only_call_refused_before_reservation(self):
        for sender, call in (
            (replace(self.sender, api_route=replace(self.api, credential_epoch="f" * 64)), self.call),
            (self.sender, replace(self.call, stage=replace(self.stage, permission_mode="plan"))),
            (replace(self.sender, path="unapproved.txt"), self.call),
        ):
            with self.assertRaises(Unavailable):
                run(sender(call))
        self.assertEqual(self.reserves, 0)

    def test_bare_assess_reservation_does_not_send(self):
        @asynccontextmanager
        async def bare(request):
            yield self.transport(request)

        with self.assertRaises(Unavailable):
            run(replace(self.sender, reserve_author=bare)(self.call))
        self.assertEqual(self.sends, [])

    def test_failed_transport_is_unconfirmed_without_retry(self):
        self.reply = lambda request: ResponsesReply(request, 503, b"")
        with self.assertRaises(UnconfirmedTurn):
            run(self.sender(self.call))
        self.assertEqual(self.reserves, 1)
        self.assertEqual(len(self.sends), 1)
        self.assertEqual(self.file.read_text(), "one task\n")

    def test_malformed_edit_after_send_is_unconfirmed_without_retry(self):
        original = self.reply

        def wrong(request):
            response = original(request)
            data = json.loads(response.body)
            data["output"][1]["arguments"] = '{"old":"one","old":"task","new":"two"}'
            return replace(response, body=json.dumps(data).encode())

        self.reply = wrong
        with self.assertRaises(UnconfirmedTurn):
            run(self.sender(self.call))
        self.assertEqual(len(self.sends), 1)
        self.assertEqual(self.file.read_text(), "one task\n")
