from dataclasses import replace
from hashlib import sha256
import asyncio
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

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
        self.guard = AsyncMock(return_value=None)
        self.evaluate = AsyncMock(side_effect=OSError("lost reply"))
        self.terminal = AsyncMock(return_value=None)
        self.client = transport.bind_native_guarded_review_client(self.route, self.profile, timeout_seconds=5)

    def receiver(self, *, core_challenge=False):
        return transport.bind_native_guarded_review_receiver(
            self.custody, self.profile, reviewer_account_sha256=self.route.account_sha256,
            host_runner=object(), assert_current=self.current, evaluate=self.evaluate,
            observe_terminal=self.terminal, core_challenge=core_challenge,
            assert_guard_current=self.guard if core_challenge else None,
            timeout_seconds=5 if core_challenge else None,
        )

    async def exchange(self, receiver, client_call):
        async def handle():
            connection, _ = await asyncio.to_thread(self.listener.accept)
            with connection:
                await receiver(connection)
        return await asyncio.gather(handle(), client_call, return_exceptions=True)

    async def test_current_receiver_uses_only_its_authenticated_guard_for_the_original(self):
        lookup = Mock(side_effect=[False, True])
        start = Mock()
        observed = object()
        observe = Mock(return_value=observed)
        prefork = Mock(return_value=True)
        endpoint = transport.OwnerEndpoint(self.path, 879)
        from uif.stokowski_cloudflare import ordinary_review_guard_transport as guard
        with patch.object(guard, "bind_current_controller_review_guard_client",
                          return_value=(lookup, start, observe, prefork)) as bind, \
             patch.object(transport, "run_native_guarded_review", new_callable=AsyncMock) as serve:
            await transport.run_foo_current_guarded_review(
                self.custody, self.profile, reviewer_account_sha256=self.route.account_sha256,
                host_runner=object(), guard_endpoint=endpoint, release_sha256="1" * 64, timeout_seconds=30,
            )
        callbacks = serve.await_args.kwargs
        bind.assert_called_once_with(endpoint=endpoint, reviewer_uid=883, control_uid=879,
                                     release_sha256="1" * 64, profile_sha256=self.profile, include_prefork=True)
        self.assertIs(callbacks["core_challenge"], True)
        with self.assertRaises(Hold):
            await callbacks["assert_guard_current"](self.request)
        await callbacks["assert_current"](self.request)
        await callbacks["evaluate"](self.request, "private sealed prompt")
        start.assert_called_once_with(self.request)
        self.assertIs(await callbacks["observe_terminal"](self.request), observed)
        observe.assert_called_once_with(self.request)
        self.assertIs(await callbacks["prefork_absent"](self.request), True)
        prefork.assert_called_once_with(self.request)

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

    def enrolled_challenge_client(self, assert_current):
        pid = os.getpid()
        self.enterContext(patch.object(transport, "_current_core_peer", return_value=pid))
        self.enterContext(patch.object(transport, "installed_core_main_pid", return_value=pid))
        self.enterContext(patch.object(transport, "_peer_equals"))
        return transport.bind_native_guarded_review_client(
            self.route, self.profile, timeout_seconds=5, assert_current=assert_current,
        )

    async def test_duplex_checks_owning_task_and_preserves_original_after_lost_ack(self):
        checked = []

        async def assert_current(request):
            self.assertIs(asyncio.current_task(), initiating_task)
            self.assertEqual(request, self.request)
            checked.append(request)

        client = self.enrolled_challenge_client(assert_current)
        receiver = self.receiver(core_challenge=True)

        async def submit():
            nonlocal initiating_task
            initiating_task = asyncio.current_task()
            return await client.submit(self.request, self.prompt)

        initiating_task = None
        errors = await self.exchange(receiver, submit())
        self.assertIsInstance(errors[0], OSError)
        self.assertIsInstance(errors[1], UnconfirmedTurn)
        self.assertEqual(checked, [self.request, self.request])
        self.evaluate.assert_awaited_once_with(self.request, self.prompt)
        self.current.assert_not_awaited()
        self.assertEqual(self.guard.await_count, 2)
        self.assertEqual(await self.exchange(receiver, self.client.observe(self.request)),
                         [None, GuardedNativeReviewState.PENDING])
        self.current.assert_awaited_once_with(self.request)
        errors = await self.exchange(receiver, self.client.submit(self.request, self.prompt))
        self.assertTrue(all(isinstance(error, (Hold, UnconfirmedTurn)) for error in errors))
        self.evaluate.assert_awaited_once()

    async def test_duplex_stale_attempt_cannot_evaluate_even_after_intent_creation(self):
        assert_current = AsyncMock(side_effect=[None, Hold("attempt changed")])
        client = self.enrolled_challenge_client(assert_current)
        receiver = self.receiver(core_challenge=True)
        errors = await self.exchange(receiver, client.submit(self.request, self.prompt))
        self.assertTrue(all(isinstance(error, (Hold, UnconfirmedTurn)) for error in errors))
        self.assertEqual(assert_current.await_count, 2)
        self.evaluate.assert_not_awaited()
        self.assertEqual(await self.exchange(receiver, self.client.observe(self.request)),
                         [None, GuardedNativeReviewState.PENDING])

    async def test_duplex_refuses_changed_request_digest_without_asserting_current(self):
        assert_current = AsyncMock(return_value=None)
        client = self.enrolled_challenge_client(assert_current)

        async def forged_challenge(connection):
            connection.setblocking(False)
            self.assertEqual(await transport._read_exact(connection, 1), transport._DUPLEX)
            await transport._read_frame(connection)
            await transport._send_frame(connection, transport.wire({
                "schema": transport._SCHEMA, "action": "assert-current",
                "nonce": "1" * 32, "request_sha256": "0" * 64,
            }))

        results = await self.exchange(forged_challenge, client.submit(self.request, self.prompt))
        self.assertIsNone(results[0])
        self.assertIsInstance(results[1], UnconfirmedTurn)
        assert_current.assert_not_awaited()

    async def test_duplex_observes_absent_and_checks_again_before_terminal_report(self):
        assert_current = AsyncMock(return_value=None)
        client = self.enrolled_challenge_client(assert_current)
        receiver = self.receiver(core_challenge=True)
        self.current.side_effect = Hold("old observer cannot authorize active requests")
        self.assertEqual(await self.exchange(receiver, client.observe(self.request)), [None, None])
        assert_current.assert_awaited_once_with(self.request)
        self.current.assert_not_awaited()

        self.evaluate.return_value = None
        self.evaluate.side_effect = None
        self.assertEqual(await self.exchange(receiver, client.submit(self.request, self.prompt)), [None, None])
        result = GuardedNativeReviewResult(self.request, "reviewer-session", '{"verdict":"approve"}')
        self.terminal.return_value = result
        assert_current.reset_mock()
        assert_current.side_effect = [None, Hold("attempt changed before result")]
        errors = await self.exchange(receiver, client.observe(self.request))
        self.assertTrue(all(isinstance(error, (Hold, UnconfirmedTurn)) for error in errors))
        self.assertEqual(assert_current.await_count, 2)
        self.current.assert_not_awaited()

        assert_current.reset_mock()
        assert_current.side_effect = None
        self.assertEqual(await self.exchange(receiver, client.observe(self.request)), [None, result])
        self.assertEqual(assert_current.await_count, 2)
        errors = await self.exchange(receiver, self.client.observe(self.request))
        self.assertTrue(all(isinstance(error, (Hold, UnconfirmedTurn)) for error in errors))
        self.current.assert_awaited_once_with(self.request)

    async def test_duplex_cancellation_closes_connection_without_evaluation(self):
        checks = 0

        async def assert_current(_request):
            nonlocal checks
            checks += 1
            if checks == 2:
                asyncio.current_task().cancel()
                await asyncio.sleep(0)

        client = self.enrolled_challenge_client(assert_current)
        receiver = self.receiver(core_challenge=True)
        errors = await self.exchange(receiver, client.submit(self.request, self.prompt))
        self.assertIsInstance(errors[0], Hold)
        self.assertIsInstance(errors[1], asyncio.CancelledError)
        self.assertEqual(checks, 2)
        self.evaluate.assert_not_awaited()
        self.assertEqual(await self.exchange(receiver, self.client.observe(self.request)),
                         [None, GuardedNativeReviewState.PENDING])

    async def test_duplex_local_guard_refuses_before_evaluation_despite_current_core(self):
        assert_current = AsyncMock(return_value=None)
        client = self.enrolled_challenge_client(assert_current)
        receiver = self.receiver(core_challenge=True)
        self.guard.side_effect = [None, Hold("reviewer guard lost its reservation")]
        errors = await self.exchange(receiver, client.submit(self.request, self.prompt))
        self.assertTrue(all(isinstance(error, (Hold, UnconfirmedTurn)) for error in errors))
        self.assertEqual(assert_current.await_count, 2)
        self.assertEqual(self.guard.await_count, 2)
        self.evaluate.assert_not_awaited()
        self.assertEqual(await self.exchange(receiver, self.client.observe(self.request)),
                         [None, GuardedNativeReviewState.PENDING])

    async def test_duplex_allows_paced_core_check_under_review_timeout(self):
        async def assert_current(_request):
            await asyncio.sleep(0.2)

        client = self.enrolled_challenge_client(assert_current)
        self.evaluate.side_effect = None
        self.evaluate.return_value = None
        receiver = self.receiver(core_challenge=True)
        with patch.object(transport, "_IO_TIMEOUT", 0.1):
            self.assertEqual(await self.exchange(receiver, client.submit(self.request, self.prompt)),
                             [None, None])
        self.assertEqual(self.guard.await_count, 2)
        self.evaluate.assert_awaited_once()
