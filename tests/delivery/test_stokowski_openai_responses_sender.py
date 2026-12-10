from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest
from unittest.mock import AsyncMock

from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.openai_quota_admission import ApiCreditEvidence, ApiRoute
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.stokowski_openai_responses_sender import (
    OpenAIResponsesSender,
    ResponsesReply,
    ResponsesReservation,
)


class ResponsesSenderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        now = datetime(2026, 12, 3, tzinfo=timezone.utc)
        self.route = ApiRoute("org-test", "project-test", "a" * 64, "snapshot", "responses.create")
        self.evidence = ApiCreditEvidence(
            self.route, now, now + timedelta(seconds=30), now + timedelta(hours=1),
            175_000_000, 175_000_000, True, True, True,
        )
        self.result = {
            "id": "resp_123", "object": "response", "model": "snapshot",
            "status": "completed", "usage": {"output_tokens": 4},
            "output": [{"type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": "Review result"}]}],
        }
        self.send = AsyncMock(side_effect=self.reply)
        self.assert_current = AsyncMock()
        self.stage = NativeStage("issue", "UIF-9", "independent-review", "review",
                                 1, 0, "b" * 64, "plan", Path("/workspace"))
        self.call = ModelCall(TurnKey("issue", "independent-review", 1, 0, "invocation",
                                      "responses", "snapshot"),
                              self.stage, "synthetic text", None, None, self.assert_current)
        self.sender = OpenAIResponsesSender(self.route, "review", 64, now + timedelta(seconds=5),
                                            self.reserve, lambda: now)

    async def reply(self, request):
        return ResponsesReply(request, 200, json.dumps(self.result).encode())

    @asynccontextmanager
    async def reserve(self, request):
        yield ResponsesReservation(request, self.evidence, "new", 0, 1_000_000, self.send)

    async def test_exact_completion(self):
        result = await self.sender(self.call)
        request, = self.send.await_args.args
        self.assertEqual((request.endpoint, request.method),
                         ("https://api.openai.com/v1/responses", "POST"))
        self.assertEqual(json.loads(request.body), {
            "model": "snapshot", "input": "synthetic text", "max_output_tokens": 64,
            "store": False, "stream": False,
        })
        self.assertEqual((result.turn, result.session_id, result.text),
                         (self.call.turn, "resp_123", "Review result"))
        self.send.assert_awaited_once()
        self.assertEqual(self.assert_current.await_count, 3)

    async def test_role_mapped_review_alias_retains_exact_turn(self):
        call = replace(self.call,stage=replace(self.stage,stage='review-again'),
                       turn=replace(self.call.turn,stage='review-again'))
        result = await self.sender(call)
        self.assertEqual(result.turn,call.turn)
        self.send.assert_awaited_once()

    async def test_known_stage_role_conflict_cannot_be_an_alias(self):
        call = replace(self.call,stage=replace(self.stage,stage='assess'),
                       turn=replace(self.call.turn,stage='assess'))
        with self.assertRaises(Unavailable):
            await self.sender(call)
        self.send.assert_not_awaited()

    async def test_unproved_funding_and_foreign_project_never_send(self):
        original = self.evidence
        for sample in (
            replace(original, hard_no_overage=False),
            replace(original, route=replace(self.route, project="other")),
            replace(original, included_balance_lower_microusd=1_000),
        ):
            self.evidence = sample
            with self.assertRaises(Unavailable):
                await self.sender(self.call)
        self.send.assert_not_awaited()

    async def test_role_and_scope_mismatch_never_send(self):
        with self.assertRaises(Unavailable):
            await self.sender(replace(self.call, stage=replace(self.stage, permission_mode="workspace-write")))
        with self.assertRaises(Unavailable):
            await self.sender(replace(self.call, turn=replace(self.call.turn, run=2)))
        self.send.assert_not_awaited()

    async def test_uncertain_result_never_substitutes(self):
        self.result["model"] = "different"
        with self.assertRaises(UnconfirmedTurn):
            await self.sender(self.call)
        self.send.assert_awaited_once()

    async def test_lost_reservation_settlement_remains_uncertain(self):
        @asynccontextmanager
        async def reserve(request):
            async with self.reserve(request) as record:
                yield record
                raise Unavailable("lost acknowledgement")

        with self.assertRaises(UnconfirmedTurn):
            await replace(self.sender, reserve=reserve)(self.call)
        self.send.assert_awaited_once()
