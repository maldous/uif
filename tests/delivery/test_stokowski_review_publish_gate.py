import asyncio
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from threading import get_ident
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from test_stokowski_normal_review_terminal import ReviewTerminalIdentityTests as _Identity
from uif.handoff_store import Hold
from uif.stokowski_review_publish_gate import install_review_publish_gate


class PublishGateTests(IsolatedAsyncioTestCase):
    def setUp(self):
        fixture = _Identity()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        self.proof, self.capture = fixture.proof, fixture.capture
        self.hint = fixture.f.p.hint
        self.stages = dict(self.proof.stage_attempts)
        self.claim = replace(self.proof.claim, attempt_id=self.stages["independent-review"])
        self.issue = SimpleNamespace(id=self.hint.issue_id)
        self.owner = SimpleNamespace(project_name="UIF", pool=SimpleNamespace(is_paused=Mock(return_value=False)),
                                     _uif_request_refill=Mock())
        self.dispatches = []
        self.read = AsyncMock(return_value=self.capture)
        self.attest = Mock(side_effect=lambda hint, sha: {"terminal_receipt_sha256": sha})
        self.record = {"attempt": self.stages["publish"]}
        self.scope = self.hint.scope_sha256

        @contextmanager
        def dispatch(owner, issue, scope, record, *, stage):
            self.dispatches.append((issue.id, stage))
            yield stage

        broker = SimpleNamespace(_owner=lambda project: (self.owner, asyncio.get_running_loop()))
        remote = SimpleNamespace(identity=self.proof.control_identity, verify_claim=Mock(return_value=True),
                                 read_claim=lambda *args: self.claim,
                                 clock=lambda: datetime.fromtimestamp(self.claim.lease.expires_at - 1, timezone.utc))
        self.composition = SimpleNamespace(bind_dispatch=dispatch, remote=remote,
            normal_delivery_proof=lambda issue_id: self.proof, ordinary_native_broker=lambda: broker)
        install_review_publish_gate(self.composition, read_terminal=self.read, attest_terminal=self.attest,
                                    issue_scopes={self.issue.id: self.scope})

    def dispatch(self, *, stage="publish", scope=None):
        with self.composition.bind_dispatch(self.owner, self.issue, scope or self.scope,
                                            self.record, stage=stage) as result:
            return result

    async def test_control_independent_callback_can_reenter_native_loop_before_reservation(self):
        loop = asyncio.get_running_loop()
        main_thread = get_ident()
        async def inspect():
            return await self.read(self.hint)
        def attest(hint, sha):
            self.assertNotEqual(get_ident(), main_thread)
            self.assertEqual(asyncio.run_coroutine_threadsafe(inspect(), loop).result(2), self.capture)
            return {"terminal_receipt_sha256": sha}
        self.attest.side_effect = attest
        wake = asyncio.Event()
        self.owner._uif_request_refill.side_effect = wake.set
        for _ in range(2):
            with self.assertRaisesRegex(Hold, "awaiting_control"):
                self.dispatch()
        self.assertEqual(self.dispatches, [])
        await asyncio.wait_for(wake.wait(), 3)
        self.assertEqual(self.dispatch(), "publish")
        self.assertEqual(len(self.dispatches), 1)
        self.attest.assert_called_once()
        self.assertEqual(self.read.await_count, 2)

    async def test_existing_publish_claim_recovers_without_new_review(self):
        self.claim = replace(self.claim, attempt_id=self.stages["publish"])
        self.assertEqual(self.dispatch(), "publish")
        self.read.assert_not_awaited()
        self.attest.assert_not_called()

    async def test_bad_evidence_or_lost_ack_never_enters_original_dispatch(self):
        done = asyncio.Event()
        async def invalid(hint):
            done.set()
            return {**self.capture, "run": False}
        self.read.side_effect = invalid
        with self.assertRaisesRegex(Hold, "awaiting_control"):
            self.dispatch()
        await asyncio.wait_for(done.wait(), 1)
        self.attest.assert_not_called()
        self.read.side_effect = None
        loop = asyncio.get_running_loop()
        called = asyncio.Event()
        def lost(*args):
            loop.call_soon_threadsafe(called.set)
            raise TimeoutError()
        self.attest.side_effect = lost
        with self.assertRaisesRegex(Hold, "awaiting_control"):
            self.dispatch()
        await asyncio.wait_for(called.wait(), 1)
        self.assertEqual(self.dispatches, [])

    async def test_foreign_or_paused_publish_stays_held_other_stages_delegate(self):
        with self.assertRaisesRegex(Hold, "scope_changed"):
            self.dispatch(scope="7"*64)
        self.owner.pool.is_paused.return_value = True
        with self.assertRaisesRegex(Hold, "owner_inactive"):
            self.dispatch()
        self.assertEqual(self.dispatch(stage="independent-review"), "independent-review")
        self.attest.assert_not_called()
