"""Join current Core, reviewer, controller and Native Pool on disposable sockets."""

import asyncio
from contextlib import nullcontext
from contextvars import ContextVar
from dataclasses import asdict
import os
from pathlib import Path
import socket
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import test_current_core_review_capacity as fixtures
from uif import stokowski_native_guarded_review as guarded
from uif import stokowski_native_guarded_review_transport as reviewer
from uif.handoff_store import Hold, decode, digest
from uif.native_model_adapter import UnconfirmedTurn
from uif.stokowski_cloudflare import ordinary_foo_review_controller_host as controller
from uif.stokowski_cloudflare import ordinary_pool_review_transport as pool
from uif.stokowski_cloudflare import ordinary_review_guard_transport as guard
from uif.stokowski_cloudflare.ordinary_foo_review_guard import TypedRoleHelper
from uif.stokowski_cloudflare.ordinary_guarded_stock_child import NATIVE_REVIEW_EVENT
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals


class CurrentCoreReviewTransportTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture = fixtures.CurrentCoreReviewCapacityTest(
            "test_posted_author_uses_one_pool_original_and_recovers_for_publication",
        )
        # Dispose reused fixture resources through this running test case.
        self.fixture.enterContext = self.enterContext
        await self.fixture.asyncSetUp()
        self.fixture.custody.directory.mkdir(mode=0o700)
        self.profile_pin = self.fixture.profile.fingerprint()
        self.release_pin = "6" * 64
        self.owner = self.fixture.owner()
        self.role_uid = ContextVar("fixture_transport_role", default=1000)
        self.pairs = set()
        self.refusals = []
        self.install_disposable_roles()

    def install_disposable_roles(self):
        # The socket transports are real. Controller and reviewer principals
        # are modelled locally since this test is not a protected host launch.
        # Check actual kernel credentials separately at each substituted edge.
        def peer_is_fixture(connection, expected_role):
            _peer_equals(connection, os.getuid())
            self.pairs.add((self.role_uid.get(), expected_role))

        role_os = SimpleNamespace(getuid=self.role_uid.get, geteuid=self.role_uid.get)
        for module in (pool, guard, controller):
            self.enterContext(patch.object(module, "os", role_os))
        for module in (pool, guard, reviewer):
            self.enterContext(patch.object(module, "_peer_equals", side_effect=peer_is_fixture))
        self.enterContext(patch.object(guarded, "os", role_os))
        self.enterContext(patch.object(reviewer, "installed_core_main_pid", return_value=os.getpid()))
        self.enterContext(patch.object(
            guarded, "read_registered_guarded_profile", return_value=self.fixture.profile,
        ))
        self.enterContext(patch.object(guarded, "verify_registered_guarded_runner"))

    def listener(self, filename):
        path = self.fixture.root / filename
        listener = self.enterContext(socket.socket(socket.AF_UNIX))
        listener.bind(str(path))
        listener.listen()
        listener.setblocking(False)
        return path, listener

    def start(self, operation, *, uid):
        async def run():
            token = self.role_uid.set(uid)
            try:
                await operation()
            finally:
                self.role_uid.reset(token)

        task = asyncio.create_task(run())
        self.addAsyncCleanup(self.stop, task)
        return task

    @staticmethod
    async def stop(task):
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def serve(self, listener, handler, *, synchronous=False):
        loop = asyncio.get_running_loop()
        while True:
            connection, _ = await loop.sock_accept(listener)
            with connection:
                connection.setblocking(True)
                try:
                    if synchronous:
                        await asyncio.to_thread(handler, connection)
                    else:
                        await handler(connection)
                except Hold as error:
                    self.refusals.append((self.role_uid.get(), str(error)))

    def helper_reply(self, request, launch):
        launch_sha256 = digest(launch)
        request_sha256 = digest(asdict(request))
        event = {
            "schema": NATIVE_REVIEW_EVENT, "request_sha256": launch_sha256,
            "evaluation_sha256": request_sha256, "thread_id": "fixture-reviewer-session",
            "turn_id": "fixture-reviewer-turn",
            "native_review": {"request_sha256": request_sha256, "candidate": request.candidate},
            "report": self.fixture.approval(),
        }
        manifest = {"workspace_sha256": launch["projection_sha256"],
                    "artifacts": {"decision-event.json": digest(event)}}
        terminal = {"request": launch_sha256, "state": "exited-clean", "exit_code": 0,
                    "output_sha256": digest(manifest)}
        return {
            "schema": "uif-role-launch/1", "request_sha256": launch_sha256,
            "state": "exited-clean", "exit_code": 0, "receipt_sha256": digest(terminal),
            "output_sha256": digest(manifest), "terminal": terminal,
            "ordinary_proof": {"launch": launch, "terminal": terminal, "manifest": manifest, "event": event},
        }

    async def test_current_guard_transports_reconcile_one_start_and_settle_same_pool_original(self):
        await self.exercise_transport(lose_claim_before_start=False)

    async def test_active_guard_lookup_refuses_lost_claim_but_retains_original_observation(self):
        await self.exercise_transport(lose_claim_before_start=True)

    async def exercise_transport(self, *, lose_claim_before_start):
        fixture = self.fixture
        publication = fixtures.publication
        reservation = await fixture.capture()
        intent = fixture.review_intent()
        fixture.save_settlement(intent)
        request = None
        starts = []
        terminal_ready = False

        def retain(fields):
            nonlocal request
            first = request is None
            request = guarded.GuardedNativeReviewRequest(**(fields | {"turn": fixture.turn}))
            if first:
                self.addCleanup(self.owner._release_fence, request.original())
            fixture.save_settlement(intent | {"guarded_review_request": fields})

        def helper_call(helper, action, slot):
            self.assertEqual(self.role_uid.get(), 879)
            self.assertEqual(helper.sha256, "7" * 64)
            self.assertIsNotNone(request)
            original = request.original()
            self.assertEqual(slot, digest({"schema": "uif-role-slot/2", "lease_id": "ordinary-review-" + original}))
            launch = decode((fixture.slots / slot / "launch.json").read_bytes())
            self.assertEqual(launch["key"]["original_id"], original)
            if action == "start":
                self.assertFalse(starts, "Guard called start again after an uncertain response")
                starts.append(slot)
            else:
                self.assertEqual(action, "observe")
            if terminal_ready:
                return self.helper_reply(request, launch)
            return {"schema": "uif-role-launch/1", "request_sha256": digest(launch),
                    "state": "running" if starts else "absent",
                    "receipt_sha256": None, "output_sha256": None, "exit_code": None}

        self.enterContext(patch.object(TypedRoleHelper, "call", new=helper_call))
        helper = TypedRoleHelper(fixture.root / "fixture-helper", "7" * 64, 879)
        pool_path, pool_listener = self.listener("pool.sock")
        guard_path, guard_listener = self.listener("guard.sock")
        reviewer_path, reviewer_listener = self.listener("reviewer.sock")

        pool_ingress = pool.bind_current_native_pool_review_ingress(
            release_sha256=self.release_pin, profile_sha256=self.profile_pin,
            core_owner=self.owner, core_route=fixture.route,
        )
        guard_ingress = controller.bind_current_controller_host(
            helper=helper, pool_endpoint=OwnerEndpoint(pool_path, 1000),
            release_sha256=self.release_pin, profile_sha256=self.profile_pin,
            role_policy_sha256=fixture.profile.role_policy_sha256,
        )
        self.start(lambda: self.serve(pool_listener, pool_ingress), uid=1000)
        self.start(lambda: self.serve(guard_listener, guard_ingress, synchronous=True), uid=879)
        self.enterContext(patch.object(reviewer, "REVIEW_SOCKET", reviewer_path))
        self.enterContext(patch.object(
            reviewer, "open_enrolled_listener", return_value=nullcontext(reviewer_listener),
        ))

        async def run_reviewer():
            await reviewer.run_foo_current_guarded_review(
                fixture.custody, self.profile_pin, reviewer_account_sha256=fixture.route.account_sha256,
                host_runner=object(), guard_endpoint=OwnerEndpoint(guard_path, 879),
                release_sha256=self.release_pin, timeout_seconds=5,
            )

        reviewer_task = self.start(run_reviewer, uid=883)
        port = guarded.bind_guarded_native_review_site_port(
            fixture.route, self.profile_pin, timeout_seconds=5, core_pool_owner=self.owner,
        )
        sender = await guarded.reserve_guarded_native_review(
            publication, fixture.stage, fixture.choice, reservation, port,
        )
        self.assertIsNotNone(sender)
        call = fixture.model_call(retain)

        if lose_claim_before_start:
            core_reply = pool._core_reply
            lost_claim = []
            settlement = fixture.workspace / ".stokowski/settlement.json"

            def change_claim_at_launch(body, action, candidate, owner, route):
                if action == "core-lookup-active":
                    original_task = fixture.core._tasks[fixture.issue.id]
                    self.assertFalse(original_task.done())
                    self.assertTrue(call.owns_review_dispatch())
                    lost_claim.append(settlement.read_bytes())
                    fixture.core.claimed.remove(fixture.issue.id)
                    self.assertFalse(call.owns_review_dispatch())
                return core_reply(body, action, candidate, owner, route)

            with patch.object(pool, "_core_reply", side_effect=change_claim_at_launch):
                with self.assertRaises(UnconfirmedTurn):
                    await sender.invoke(call)
            self.assertEqual(lost_claim, [settlement.read_bytes()])
            self.assertEqual(starts, [])
            self.assertIn((1000, "ordinary_core_review_start_custody"), self.refusals)
            self.assertIsNotNone(request)
            runner = self.owner.lookup_core_review(request, route=fixture.route)
            self.assertIs(await port.observe(request), guarded.GuardedNativeReviewState.PENDING)
            self.assertEqual(self.owner.lookup_core_review(request, route=fixture.route), runner)
            self.assertEqual([event for event in fixture.events() if event[1] == "admitted"],
                             [(runner["lease_id"], "admitted")])
            return

        send_frame = reviewer._send_frame
        lost_ack = []

        async def drop_one_ack(connection, raw, *, prefix=b""):
            if (self.role_uid.get() == 883 and decode(raw, limit=reviewer._FRAME_LIMIT).get("state") == "recorded"
                    and not lost_ack):
                lost_ack.append(True)
                raise OSError("disposable lost review acknowledgement")
            await send_frame(connection, raw, prefix=prefix)

        with patch.object(reviewer, "_send_frame", side_effect=drop_one_ack):
            with self.assertRaises(UnconfirmedTurn):
                await sender.invoke(call)
        self.assertTrue(lost_ack)
        self.assertEqual(self.refusals, [])
        self.assertIsNotNone(request)
        runner = self.owner.lookup_core_review(request, route=fixture.route)
        self.assertEqual(starts, [runner["slot"]])
        self.assertEqual([event for event in fixture.events() if event[1] == "admitted"],
                         [(runner["lease_id"], "admitted")])

        await self.stop(reviewer_task)
        self.start(run_reviewer, uid=883)
        self.assertIs(await port.observe(request), guarded.GuardedNativeReviewState.PENDING)
        self.assertEqual(starts, [runner["slot"]])
        terminal_ready = True
        result = await sender.invoke(call)
        self.assertEqual(result.session_id, "fixture-reviewer-session")
        self.assertEqual(starts, [runner["slot"]])
        fixture.quota.assert_awaited_once()
        rows = fixture.pool_module.Pool(fixture.trust.pool_root, fixture.trust.capacity).status()
        self.assertEqual([(row["id"], row["status"], row["outcome"]) for row in rows],
                         [(runner["lease_id"], "finished", "succeeded")])
        self.assertIn((1000, 883), self.pairs)
        self.assertIn((883, 879), self.pairs)
        self.assertIn((879, 883), self.pairs)
        self.assertIn((879, 1000), self.pairs)
        self.assertIn((1000, 879), self.pairs)
        loaded = fixtures.core_report.load(fixture.workspace, result.text)
        self.assertTrue(publication.retain_acceptance(fixture.workspace, fixture.issue, fixture.stage.run, loaded))
        record = publication.accepted(
            fixture.workspace, fixture.issue, fixture.stage.run, fixture.authority | {"role": "publish"},
        )
        self.assertEqual(record["binding"]["candidate"], request.candidate)
