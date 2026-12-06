"""Verify ordinary review recovery after a disposable process exits mid-effect."""

import asyncio
from contextlib import closing, nullcontext
from contextvars import ContextVar
from dataclasses import asdict, replace
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import signal
import sqlite3
import traceback
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import test_current_core_review_capacity as fixtures
import test_current_core_review_transport as transport_fixtures
from uif import stokowski_native_guarded_review as guarded
from uif import stokowski_native_guarded_review_transport as reviewer
from uif.handoff_store import Hold, decode, digest, wire
from uif.native_model_adapter import TurnKey, Unavailable
from uif.stokowski_cloudflare import ordinary_foo_review_controller_host as controller
from uif.stokowski_cloudflare import ordinary_pool_owner_review as pool_owner
from uif.stokowski_cloudflare import ordinary_pool_review_transport as pool
from uif.stokowski_cloudflare.ordinary_foo_review_guard import TypedRoleHelper
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint


class CurrentCoreReviewProcessRecoveryTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture = fixtures.CurrentCoreReviewCapacityTest(
            "test_posted_author_uses_one_pool_original_and_recovers_for_publication",
        )
        self.fixture.enterContext = self.enterContext
        await self.fixture.asyncSetUp()

    def simulate_reviewer_enrollment(self):
        fixture = self.fixture
        fixture.custody.directory.mkdir(mode=0o700)
        self.enterContext(patch.object(guarded, "os", SimpleNamespace(geteuid=lambda: 883)))
        self.enterContext(patch.object(guarded, "read_registered_guarded_profile", return_value=fixture.profile))
        self.enterContext(patch.object(guarded, "verify_registered_guarded_runner"))

    def worker_exit(self, action, expected):
        """Exit in a distinct process without unwinding locks or Python contexts."""
        pid = os.fork()
        if pid == 0:
            signal.alarm(8)
            try:
                asyncio.run(action())
            except BaseException:
                traceback.print_exc()
                os._exit(1)
            os._exit(0)
        _, status = os.waitpid(pid, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), expected)

    async def crash_pool_owner_before_marker(self):
        fixture = self.fixture
        publication = fixtures.publication
        settlement_path = Path(".stokowski/settlement.json")
        store_original = pool_owner._retain_handoff_original

        def die_after_pool_commit(root, name, raw, limit):
            if name.endswith(".core-admitted"):
                os._exit(73)
            return store_original(root, name, raw, limit)

        async def first_owner():
            reservation = await fixture.capture()
            intent = fixture.review_intent()
            fixture.save_settlement(intent)

            def retain(fields):
                fixture.save_settlement(intent | {"guarded_review_request": fields})

            async def forbidden(*_):
                raise AssertionError("Review transport called before the admission marker")

            owner = fixture.owner()
            port = guarded.GuardedNativeReviewPort(
                fixture.route, fixture.profile.fingerprint(), forbidden, forbidden,
                core_pool_owner=owner,
            )
            sender = await guarded.reserve_guarded_native_review(
                publication, fixture.stage, fixture.choice, reservation, port,
            )
            with patch.object(pool_owner, "_retain_handoff_original", side_effect=die_after_pool_commit):
                await sender.invoke(fixture.model_call(retain))

        self.worker_exit(first_owner, 73)
        retained = publication.read(fixture.workspace, settlement_path)
        fields = retained["guarded_review_request"]
        request = guarded.GuardedNativeReviewRequest(**(fields | {"turn": TurnKey(**fields["turn"])}))
        return request, retained

    async def test_pool_commit_before_admitted_marker_can_be_observed_and_settled_cold(self):
        fixture = self.fixture
        publication = fixtures.publication
        settlement_path = Path(".stokowski/settlement.json")
        request, retained = await self.crash_pool_owner_before_marker()
        original = request.original()
        lease_id = "ordinary-review-" + original
        marker = fixture.records / (original + ".core-admitted")
        record_path = fixture.records / (original + ".core-review")
        record = record_path.read_bytes()
        runner = decode(record)["runner_request"]
        self.assertFalse(marker.exists())
        self.assertEqual(runner["lease_id"], lease_id)
        self.assertEqual([event for event in fixture.events() if event[1] == "admitted"],
                         [(lease_id, "admitted")])

        reopened = fixture.owner()
        with patch.object(reopened, "_hold_fence", side_effect=AssertionError("Cold lookup acquired a live fence")):
            self.assertEqual(reopened.lookup_core_review(request, route=fixture.route), runner)
        self.assertIsNone(reopened.lookup_active_core_review(request, route=fixture.route))
        with self.assertRaises(Hold):
            reopened.lookup_core_review(
                request, route=replace(fixture.route, credential_epoch_sha256="9" * 64),
            )

        launch_path = fixture.slots / runner["slot"] / "launch.json"
        launch_raw = launch_path.read_bytes()
        try:
            launch_path.write_bytes(wire(decode(launch_raw) | {"projection_sha256": "9" * 64}))
            with self.assertRaisesRegex(Hold, "ordinary_core_review_slot_pin"):
                reopened.lookup_core_review(request, route=fixture.route)
        finally:
            launch_path.write_bytes(launch_raw)

        database = fixture.trust.pool_root / "state.sqlite"
        with closing(sqlite3.connect(database)) as connection:
            (fingerprint,) = connection.execute(
                "SELECT fingerprint FROM leases WHERE id=?", (lease_id,),
            ).fetchone()
            try:
                with connection:
                    connection.execute("UPDATE leases SET fingerprint=? WHERE id=?", ("9" * 64, lease_id))
                with self.assertRaisesRegex(Hold, "ordinary_core_review_lease"):
                    reopened.lookup_core_review(request, route=fixture.route)
            finally:
                with connection:
                    connection.execute("UPDATE leases SET fingerprint=? WHERE id=?", (fingerprint, lease_id))

        moved = database.with_suffix(".retained")
        database.rename(moved)
        try:
            with self.assertRaisesRegex(Hold, "ordinary_core_review_pool_unavailable"):
                reopened.lookup_core_review(request, route=fixture.route)
            self.assertFalse(database.exists())
        finally:
            moved.rename(database)

        terminal = {"state": "exited-clean", "request": runner["launch_sha256"], "exit_code": 0}
        receipt = {"state": terminal["state"], "request_sha256": terminal["request"],
                   "receipt_sha256": digest(terminal), "exit_code": 0, "terminal": terminal}

        self.simulate_reviewer_enrollment()
        observed = []

        async def observe_guard(candidate):
            self.assertEqual(candidate, request)
            observed.append(candidate.original())
            reopened.settle_core_review(candidate, receipt, route=fixture.route)
            return guarded.GuardedNativeReviewResult(
                candidate, "fixture-cold-reviewer", wire(fixture.approval()).decode(),
            )

        async def forbidden(*_):
            raise AssertionError("Cold observation invoked active Core assertion or reviewer start")

        _, observe = guarded.bind_guarded_native_review_worker(
            fixture.custody, request.reviewer_profile_sha256,
            reviewer_account_sha256=request.reviewer_account_sha256, host_runner=object(),
            assert_current=forbidden, evaluate=forbidden, observe_terminal=observe_guard,
            prefork_absent=forbidden,
        )
        self.assertIsNone(await observe(request))
        self.assertEqual(observed, [])
        self.assertIsNone(await observe(request, reconcile_unrecorded=True))
        self.assertEqual(observed, [original])
        self.assertEqual(list(fixture.custody.directory.iterdir()), [])
        self.assertFalse((fixture.workspace / publication.RECORD).exists())
        reopened.settle_core_review(request, receipt, route=fixture.route)
        self.assertFalse(marker.exists())
        self.assertEqual(record_path.read_bytes(), record)
        self.assertEqual(publication.read(fixture.workspace, settlement_path), retained)
        self.assertEqual([event for event in fixture.events() if not event[1].startswith("admission_policy:")],
                         [(lease_id, "admitted"), (lease_id, "reconciled_succeeded")])
        fixture.quota.assert_not_awaited()

    async def test_cold_passive_absence_without_terminal_proof_keeps_native_lease(self):
        fixture = self.fixture
        request, retained = await self.crash_pool_owner_before_marker()
        original = request.original()
        lease_id = "ordinary-review-" + original
        marker = fixture.records / (original + ".core-admitted")
        lock = fixture.trust.operation_root / (original + ".lock")
        # Waiting for the old process also proves its live flock is gone.
        with lock.open("rb") as stream:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        owner = fixture.owner()
        runner = owner.lookup_core_review(request, route=fixture.route)
        self.assertEqual(runner["lease_id"], lease_id)
        self.assertIsNone(owner.lookup_active_core_review(request, route=fixture.route))
        self.assertFalse(marker.exists())
        before = fixture.events()

        # Use the same real Unix sockets and disposable UID enrolment as the
        # joined active workflow, without a Core launch closure or live grant.
        transport = transport_fixtures.CurrentCoreReviewTransportTest()
        transport.fixture = fixture
        transport.enterContext = self.enterContext
        transport.addAsyncCleanup = self.addAsyncCleanup
        transport.role_uid = ContextVar("cold_fixture_role", default=1000)
        transport.pairs, transport.refusals = set(), []
        transport.install_disposable_roles()
        fixture.custody.directory.mkdir(mode=0o700)
        profile = fixture.profile.fingerprint()
        release = "6" * 64
        pool_path, pool_listener = transport.listener("cold-pool.sock")
        guard_path, guard_listener = transport.listener("cold-guard.sock")
        reviewer_path, reviewer_listener = transport.listener("cold-review.sock")
        calls = []

        def helper_call(_helper, action, slot):
            self.assertEqual(transport.role_uid.get(), 879)
            self.assertEqual((action, slot), ("observe", runner["slot"]))
            calls.append(action)
            return {"schema": "uif-role-launch/1", "request_sha256": runner["launch_sha256"],
                    "state": "absent", "receipt_sha256": None, "output_sha256": None, "exit_code": None}

        self.enterContext(patch.object(TypedRoleHelper, "call", new=helper_call))
        native = pool.bind_current_native_pool_review_ingress(
            release_sha256=release, profile_sha256=profile, core_owner=owner, core_route=fixture.route,
        )
        guard = controller.bind_current_controller_host(
            helper=TypedRoleHelper(fixture.root / "fixture-helper", "7" * 64, 879),
            pool_endpoint=OwnerEndpoint(pool_path, 1000), release_sha256=release, profile_sha256=profile,
            role_policy_sha256=fixture.profile.role_policy_sha256,
        )
        transport.start(lambda: transport.serve(pool_listener, native), uid=1000)
        transport.start(lambda: transport.serve(guard_listener, guard, synchronous=True), uid=879)
        self.enterContext(patch.object(reviewer, "REVIEW_SOCKET", reviewer_path))
        self.enterContext(patch.object(
            reviewer, "open_enrolled_listener", return_value=nullcontext(reviewer_listener),
        ))

        async def run_reviewer():
            await reviewer.run_foo_current_guarded_review(
                fixture.custody, profile, reviewer_account_sha256=fixture.route.account_sha256,
                host_runner=object(), guard_endpoint=OwnerEndpoint(guard_path, 879),
                release_sha256=release, timeout_seconds=5,
            )

        transport.start(run_reviewer, uid=883)
        client = reviewer.bind_native_guarded_review_client(fixture.route, profile, timeout_seconds=5)
        self.assertIsNone(await client.observe(request))
        self.assertEqual(calls, ["observe"])
        self.assertEqual(transport.refusals, [])
        self.assertEqual(fixture.events(), before)
        rows = fixture.pool_module.Pool(fixture.trust.pool_root, fixture.trust.capacity).status()
        self.assertEqual([(row["id"], row["status"], row["outcome"]) for row in rows],
                         [(lease_id, "running", None)])
        self.assertFalse(marker.exists())
        self.assertFalse((fixture.records / (original + ".core-terminal")).exists())
        self.assertEqual(list(fixture.custody.directory.iterdir()), [])
        self.assertEqual(fixtures.publication.read(fixture.workspace, Path(".stokowski/settlement.json")), retained)
        self.assertFalse((fixture.workspace / fixtures.publication.RECORD).exists())
        fixture.quota.assert_not_awaited()

    async def test_reviewer_death_after_intent_recovers_only_observed_prefork_original(self):
        fixture = self.fixture
        reservation = await fixture.capture()
        prompt = "Independently check the disposable candidate."
        request = guarded.GuardedNativeReviewRequest(
            fixture.turn, fixture.stage.scope_sha256,
            *(sha256(raw).hexdigest() for raw in (
                reservation.checkpoint_json, reservation.author_settlement_json,
                reservation.authority_json, reservation.comments_json,
            )),
            fixture.binding["candidate"], fixture.author["session_id"],
            fixture.profile.fingerprint(), fixture.route.account_sha256,
            sha256(prompt.encode()).hexdigest(),
        )
        self.simulate_reviewer_enrollment()
        starts = fixture.root / "fixture-guard-start"
        guard_proves_absent = False
        claim_lost_during_proof = False
        saved_terminal = None
        store_original = guarded._retain_handoff_original

        async def evaluate(candidate, observed_prompt):
            self.assertEqual((candidate, observed_prompt), (request, prompt))
            with starts.open("x") as marker:
                marker.write(candidate.original())

        async def assert_current(candidate):
            self.assertEqual(candidate, request)
            await fixture.assert_current()

        async def prefork_absent(candidate):
            self.assertEqual(candidate, request)
            if claim_lost_during_proof:
                fixture.core.claimed.remove(fixture.issue.id)
            return guard_proves_absent and not starts.exists()

        async def observe_terminal(candidate):
            self.assertEqual(candidate, request)
            return saved_terminal

        def worker():
            return guarded.bind_guarded_native_review_worker(
                fixture.custody, request.reviewer_profile_sha256,
                reviewer_account_sha256=request.reviewer_account_sha256, host_runner=object(),
                assert_current=assert_current, evaluate=evaluate, observe_terminal=observe_terminal,
                prefork_absent=prefork_absent,
            )

        def die_after_intent(root, name, raw, limit):
            retained = store_original(root, name, raw, limit)
            if name.endswith(".native-review-intent"):
                os._exit(74)
            return retained

        async def first_reviewer():
            fixture.core._tasks[fixture.issue.id] = asyncio.current_task()
            submit, _ = worker()
            with patch.object(guarded, "_retain_handoff_original", side_effect=die_after_intent):
                await submit(request, prompt)

        self.worker_exit(first_reviewer, 74)
        intent_path = fixture.custody.directory / (request.original() + ".native-review-intent")
        intent = intent_path.read_bytes()
        self.assertEqual(decode(intent)["request"], asdict(request))
        self.assertFalse(starts.exists())
        submit, observe = worker()
        self.assertIs(await observe(request), guarded.GuardedNativeReviewState.PENDING)
        await submit(request, prompt)
        self.assertFalse(starts.exists(), "Uncertain pre-fork observation authorized a start")

        guard_proves_absent = True
        self.assertIs(await observe(request), guarded.GuardedNativeReviewState.UNSTARTED)
        self.assertFalse(starts.exists(), "Read-only pre-fork observation authorized a start")
        claim_lost_during_proof = True
        with self.assertRaisesRegex(Unavailable, "owner changed"):
            await submit(request, prompt)
        self.assertFalse(starts.exists(), "Changed claim authorized a start")

        claim_lost_during_proof = False
        fixture.core.claimed.add(fixture.issue.id)
        await submit(request, prompt)
        self.assertTrue(starts.exists(), "Cold worker ignored the durably retained pre-fork intent")
        self.assertEqual(starts.read_text(), request.original())
        self.assertIs(await observe(request), guarded.GuardedNativeReviewState.PENDING)
        await submit(request, prompt)  # Observed earlier fork; must not run evaluate again.
        saved_terminal = guarded.GuardedNativeReviewResult(
            request, "fixture-reviewer-session", wire(fixture.approval()).decode(),
        )
        self.assertEqual(await observe(request), saved_terminal)
        saved_submit, saved_observe = worker()
        await saved_submit(request, prompt)
        self.assertEqual(await saved_observe(request), saved_terminal)
        self.assertEqual(intent_path.read_bytes(), intent)
