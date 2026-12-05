from dataclasses import replace
from hashlib import sha256
import asyncio
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold
from uif.native_model_adapter import TurnKey, UnconfirmedTurn
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody
from uif.stokowski_native_guarded_review import (
    GuardedNativeReviewRequest, GuardedNativeReviewResult, GuardedNativeReviewState,
)
from uif import stokowski_native_guarded_review_transport as transport


class NativeGuardedReviewTransportTests(IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.listener = self.enterContext(socket.socket(socket.AF_UNIX))
        self.path = root / "review.sock"
        self.listener.bind(str(self.path))
        self.listener.listen()
        self.listener.settimeout(5)
        self.custody = ReviewCustody(root / "custody", AuthorityIdentity(
            "fixture", "1" * 64, "2" * 64, "review",
        ), 883, 1000)
        self.custody.directory.mkdir(mode=0o700)
        self.profile = "f" * 64
        self.route = ProviderRoute(
            "guarded-review", "codex", "codex", "fixture-model", "a" * 64, "b" * 64,
            "c" * 64, "d" * 64, "00000000-0000-4000-8000-000000000001",
            "00000000-0000-4000-8000-000000000002", "maldous/uif", frozenset({"review"}),
        )
        self.prompt = "Review the disposable candidate."
        self.request = GuardedNativeReviewRequest(
            TurnKey("00000000-0000-4000-8000-000000000003", "independent-review",
                    8, 1, "4" * 32, "codex", self.route.model),
            "3" * 64, "4" * 64, "5" * 64, "6" * 64, "7" * 64, "8" * 40,
            "author-session", self.profile, self.route.account_sha256,
            sha256(self.prompt.encode()).hexdigest(),
        )
        self.enterContext(patch.object(transport, "REVIEW_SOCKET", self.path))
        worker = "uif.stokowski_native_guarded_review"
        self.enterContext(patch(worker + ".os", SimpleNamespace(geteuid=lambda: 883)))
        self.enterContext(patch(worker + ".read_registered_guarded_profile",
                                return_value=SimpleNamespace(model=self.route.model)))
        self.enterContext(patch(worker + ".verify_registered_guarded_runner"))
        self.current = AsyncMock()
        self.evaluate = AsyncMock(side_effect=OSError("lost reply"))
        self.terminal = AsyncMock(return_value=None)
        self.client = transport.bind_native_guarded_review_client(self.route, self.profile, timeout_seconds=5)

    def receiver(self):
        return transport.bind_native_guarded_review_receiver(
            self.custody, self.profile, reviewer_account_sha256=self.route.account_sha256,
            host_runner=object(), assert_current=self.current, evaluate=self.evaluate,
            observe_terminal=self.terminal,
        )

    async def exchange(self, receiver, client_call):
        async def handle():
            connection, _ = await asyncio.to_thread(self.listener.accept)
            with connection:
                await receiver(connection)
        return await asyncio.gather(handle(), client_call, return_exceptions=True)

    async def test_original_ack_loss_restart_and_exact_report(self):
        pid = os.getpid()
        # Keep real kernel sockets for framing. The CI identity stands in for
        # the separately enrolled Core UID and reviewer UID.
        self.enterContext(patch.object(transport, "_current_core_peer", return_value=pid))
        self.enterContext(patch.object(transport, "installed_core_main_pid", return_value=pid))
        self.enterContext(patch.object(transport, "_peer_equals"))
        first = self.receiver()
        self.assertEqual(await self.exchange(first, self.client.observe(self.request)), [None, None])
        errors = await self.exchange(first, self.client.submit(self.request, self.prompt))
        self.assertIsInstance(errors[0], OSError)
        self.assertIsInstance(errors[1], UnconfirmedTurn)

        reopened = self.receiver()
        self.assertEqual(await self.exchange(reopened, self.client.observe(self.request)),
                         [None, GuardedNativeReviewState.PENDING])
        self.assertEqual(await self.exchange(reopened, self.client.submit(self.request, self.prompt)),
                         [None, None])
        wrong = replace(self.request, candidate="9" * 40)
        errors = await self.exchange(reopened, self.client.observe(wrong))
        self.assertTrue(all(isinstance(error, UnconfirmedTurn) for error in errors))

        result = GuardedNativeReviewResult(self.request, "reviewer-session", '{"verdict":"approve"}')
        self.terminal.return_value = result
        self.assertEqual(await self.exchange(reopened, self.client.observe(self.request)), [None, result])
        self.terminal.reset_mock()
        self.assertEqual(await self.exchange(self.receiver(), self.client.observe(self.request)), [None, result])
        self.terminal.assert_not_awaited()
        self.evaluate.assert_awaited_once_with(self.request, self.prompt)

        self.current.side_effect = Hold("native-review-attempt-expired")
        errors = await self.exchange(self.receiver(), self.client.observe(self.request))
        self.assertIsInstance(errors[0], Hold)
        self.assertIsInstance(errors[1], UnconfirmedTurn)
        self.terminal.assert_not_awaited()
        self.evaluate.assert_awaited_once()

    async def test_unowned_peer_cannot_reach_callback(self):
        self.enterContext(patch.object(transport, "installed_core_main_pid", return_value=os.getpid() + 1))
        self.enterContext(patch.object(transport, "_peer_equals"))
        errors = await self.exchange(self.receiver(), self.client.submit(self.request, self.prompt))
        self.assertIsInstance(errors[0], Hold)
        self.assertIsInstance(errors[1], UnconfirmedTurn)
        self.current.assert_not_awaited()
        self.evaluate.assert_not_awaited()
        self.assertFalse(list(self.custody.directory.iterdir()))
