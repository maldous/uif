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
