import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest

from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.stokowski_cloudflare.account_admission import AccountUsageEvidence, FreeRoute
from uif.stokowski_cloudflare.client import MODEL_RESERVATIONS
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.stokowski_workers_ai_sender import (
    RUNNER, WorkersAIReply, WorkersAIReservation, WorkersAISender,
)


NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)
MODEL = "@cf/openai/gpt-oss-20b"
ROUTE = FreeRoute("a" * 32, MODEL, None, "b" * 64)
STAGE = NativeStage("issue", "UIF-1", "investigate", "author", 1, 0, "scope", "plan", Path("."))
TURN = TurnKey("issue", "investigate", 1, 0, "operation", RUNNER, MODEL)


def evidence(route=ROUTE):
    return AccountUsageEvidence(
        route, NOW.date().isoformat(), NOW, NOW + timedelta(seconds=60),
        0, 0, True, True,
    )


class DirectWorkersAISenderTests(unittest.IsolatedAsyncioTestCase):
    def call(self, *, current=None):
        async def asserted():
            if current is not None:
                await current()
        return ModelCall(TURN, STAGE, "Synthetic prompt", None, None, asserted)

    def sender(self, reserve):
        return WorkersAISender(ROUTE, "author", NOW + timedelta(seconds=30), reserve,
                               now=lambda: NOW)

    async def test_typed_direct_reply_follows_fresh_reservation(self):
        seen = []

        @asynccontextmanager
        async def reserve(request):
            async def send_once(bound):
                seen.append(bound)
                return WorkersAIReply(bound, "direct-fixture", MODEL, "fixture result", 3)
            yield WorkersAIReservation(
                request, evidence(), 0, MODEL_RESERVATIONS[MODEL], send_once,
            )

        result = await self.sender(reserve)(self.call())

        self.assertEqual(result.turn, TURN)
        self.assertEqual(result.session_id, "direct-fixture")
        self.assertEqual(result.text, "fixture result")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].route, ROUTE)
        self.assertIn(b'"model":"@cf/openai/gpt-oss-20b"', seen[0].body)
        self.assertNotIn(b"gateway", seen[0].body)

    async def test_review_alias_retains_bound_role_and_turn(self):
        seen = []
        @asynccontextmanager
        async def reserve(request):
            async def send(bound):
                seen.append(bound)
                return WorkersAIReply(bound,'review-original',MODEL,'review result',3)
            yield WorkersAIReservation(request,evidence(),0,MODEL_RESERVATIONS[MODEL],send)
        stage = replace(STAGE,stage='review-again',role='review')
        turn = replace(TURN,stage='review-again')
        call = replace(self.call(),stage=stage,turn=turn)
        result = await replace(self.sender(reserve),role='review')(call)
        self.assertEqual(result.turn,turn)
        self.assertEqual(len(seen),1)
        with self.assertRaises(Unavailable):
            await replace(self.sender(reserve),role='review')(
                replace(call,stage=replace(stage,stage='investigate'),turn=replace(turn,stage='investigate')))
        self.assertEqual(len(seen),1)

    async def test_pre_send_refusal_never_invokes_transport(self):
        sent = False

        @asynccontextmanager
        async def reserve(request):
            async def send_once(bound):
                nonlocal sent
                sent = True
                raise AssertionError("must not send")
            yield WorkersAIReservation(request, evidence(), 0, 1, send_once)

        with self.assertRaises(Unavailable):
            await self.sender(reserve)(self.call())
        self.assertFalse(sent)

    async def test_post_send_failure_is_uncertain(self):
        @asynccontextmanager
        async def reserve(request):
            async def send_once(bound):
                raise OSError("transport disconnected")
            yield WorkersAIReservation(
                request, evidence(), 0, MODEL_RESERVATIONS[MODEL], send_once,
            )

        with self.assertRaises(UnconfirmedTurn):
            await self.sender(reserve)(self.call())

    async def test_rejects_non_direct_route_before_reservation(self):
        called = False

        @asynccontextmanager
        async def reserve(request):
            nonlocal called
            called = True
            yield None

        sender = replace(self.sender(reserve), route=replace(ROUTE, gateway_id="paid-route"))
        with self.assertRaises(Unavailable):
            await sender(self.call())
        self.assertFalse(called)
