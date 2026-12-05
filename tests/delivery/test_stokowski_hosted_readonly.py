from dataclasses import replace
from pathlib import Path
from time import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from uif.native_model_adapter import ModelResult, UnconfirmedTurn
from uif.provider_pool import ProviderRoute
from uif.stokowski_hosted_readonly import HostedReadOnlySender, VerifiedAntigravityReview
from uif.stokowski_native_provider_runner import ModelCall, NativeStage


class HostedReviewerTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_antigravity_review_requires_current_enrolled_receipt(self):
        route = ProviderRoute(
            "review", "antigravity", "agy", "gemini-4-hydrogen-low",
            "a" * 64, "b" * 64, "c" * 64, "d" * 64, "workspace", "project", "maldous/uif",
            frozenset({"review"}),
        )
        stage = NativeStage("issue", "UIF-TEST", "independent-review", "review",
                            1, 0, "d" * 64, "plan", Path("/fixture"))
        turn = SimpleNamespace(runner=route.client, model=route.model)
        call = ModelCall(turn, stage, "synthetic candidate", None, None, AsyncMock())
        now = time()
        result = ModelResult(turn, "session", '{"verdict":"approve"}')
        receipt = VerifiedAntigravityReview(
            result, route.account_sha256, route.credential_epoch_sha256, route.model,
            now, now + 60, True, False, True,
        )
        callback = AsyncMock(return_value=receipt)
        sender = HostedReadOnlySender(route, "review", callback)
        self.assertIs(await sender(call), result)
        for field, bad in (
            ("account_sha256", "e" * 64), ("credential_epoch_sha256", "f" * 64),
            ("credits_enabled", True), ("included_quota", False),
            ("repository_inaccessible", False), ("observed_at", now - 91),
        ):
            callback.return_value = replace(receipt, **{field: bad})
            with self.assertRaises(UnconfirmedTurn):
                await sender(call)

    async def test_openrouter_review_requires_separate_read_only_worker(self):
        from uif.stokowski_hosted_readonly import VerifiedOpenRouterCompletion
        from uif.stokowski_trial_openrouter_readback import REVIEW_MODEL, EXACT_REVIEW_MODEL

        route = ProviderRoute("review", "openrouter", "opencode", REVIEW_MODEL,
                              "a" * 64, "b" * 64, "c" * 64, "d" * 64,
                              "workspace", "project", "maldous/uif", frozenset({"review"}))
        stage = NativeStage("issue", "UIF-TEST", "independent-review", "review",
                            1, 0, "d" * 64, "plan", Path("/fixture"))
        turn = SimpleNamespace(runner=route.client, model=route.model)
        call = ModelCall(turn, stage, "synthetic candidate", None, None, AsyncMock())
        result = ModelResult(turn, "gen-distinct-review", '{"verdict":"approve"}')
        receipt = VerifiedOpenRouterCompletion(
            result,
            {"id": result.session_id, "model": REVIEW_MODEL, "provider": "Nvidia", "usage": {"cost": 0},
             "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": result.text}}]},
            {"id": result.session_id, "model": EXACT_REVIEW_MODEL, "provider_name": "Nvidia", "total_cost": 0},
            883, True, route.account_sha256, route.credential_epoch_sha256,
        )
        endpoint = AsyncMock(return_value=receipt)
        sender = HostedReadOnlySender(route, "review", endpoint)
        self.assertIs(await sender(call), result)
        for field, value in (("reviewer_uid", 1000), ("repository_inaccessible", False),
                             ("credential_epoch_sha256", "e" * 64)):
            endpoint.return_value = replace(receipt, **{field: value})
            with self.assertRaises(UnconfirmedTurn):
                await sender(call)
