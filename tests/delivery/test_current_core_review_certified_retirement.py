"""Join cold no-fork retirement with real process and Pool persistence."""

import asyncio
from contextlib import ExitStack
from contextlib import nullcontext
from contextvars import ContextVar
from dataclasses import asdict, replace
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import signal
import shutil
import sys
import traceback
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import test_current_core_review_capacity as fixtures
import test_current_core_review_transport as sockets
from uif import stokowski_native_guarded_review as guarded
from uif import stokowski_native_guarded_review_transport as reviewer
from uif.handoff_store import Hold, decode, digest, wire
from uif.native_model_adapter import TurnKey, UnconfirmedTurn
from uif.stokowski_cloudflare import ordinary_foo_review_controller_host as controller
from uif.stokowski_cloudflare import ordinary_guarded_stock_child as stock_child
from uif.stokowski_cloudflare import ordinary_pool_owner_review as pool_owner
from uif.stokowski_cloudflare import ordinary_pool_review_transport as pool
from uif.stokowski_cloudflare.ordinary_foo_review_guard import TypedRoleHelper
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_review_generation import CoreReviewGenerationCustody
from uif.stokowski_native_provider_runner import install_provider_runner
from uif.stokowski_native_review_retry import RETRY_READY


BROKER_SOURCE = Path("/var/tmp/uif1348-effective-role-package.bhtcrozt/uif/role_broker.py")
RENDERER = Path(__file__).resolve().parents[2] / "tools/delivery/transform_ordinary_review_broker.py"
SETTLEMENT = Path(".stokowski/settlement.json")


class CertifiedCoreReviewRetirementTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if not BROKER_SOURCE.is_file():
            self.skipTest("Requires the retained exact Foo typed broker preimage")
        self.fixture = fixtures.CurrentCoreReviewCapacityTest(
            "test_posted_author_uses_one_pool_original_and_recovers_for_publication",
        )
        self.fixture.enterContext = self.enterContext
        await self.fixture.asyncSetUp()
        fixture = self.fixture
        runtime = fixture.root / "runtime"
        runtime.mkdir(mode=0o700)
        fixture.slots = runtime / "ordinary-review"
        fixture.slots.mkdir(mode=0o700)
        fixture.records = fixture.slots / "records"
        fixture.records.mkdir(mode=0o700)
        operations = fixture.slots / "operations"
        operations.mkdir(mode=0o700)
        fixture.trust = replace(fixture.trust, pool_root=runtime / "pool", operation_root=operations)
        self.cgroup_root = fixture.root / "cgroups"
        self.cgroup_root.mkdir(mode=0o700)

    def native_owner(self):
        fixture = self.fixture
        return pool_owner.OrdinaryPoolReviewOwner(
            custody=fixture.custody, trust=fixture.trust, record_root=fixture.records,
            pool_class=fixture.pool_module.Pool,
            prepare_launch=self.forbidden,
            admission_errors=(fixture.pool_module.AdmissionError,),
            core_profile=fixture.profile, core_route=fixture.route, core_provider=fixture.quota,
            core_timeout_seconds=60, core_slot_root=fixture.slots,
            core_generation=CoreReviewGenerationCustody(current_main_pid=os.getpid, unit="stokowski-foo.service"),
        )

    @staticmethod
    def forbidden(*args, **kwargs):
        raise AssertionError("Retirement attempted an active launch or legacy action")

    def start_original_process(self):
        """Pause the real owner after Pool commit, then allow a true cold exit."""
        fixture = self.fixture
        ready_read, ready_write = os.pipe()
        exit_read, exit_write = os.pipe()
        persist = pool_owner._retain_handoff_original

        def pause_before_marker(root, name, raw, limit):
            if name.endswith(".core-admitted"):
                process = Path(f"/proc/{os.getpid()}/stat").read_text()
                start_ticks = int(process.rsplit(")", 1)[1].split()[19])
                os.write(ready_write, str(start_ticks).encode())
                os.close(ready_write)
                os.read(exit_read, 1)
                os._exit(73)
            return persist(root, name, raw, limit)

        async def original_owner():
            reservation = await fixture.capture()
            intent = fixture.review_intent() | {"metrics": {}}
            fixture.save_settlement(intent)
            owner = self.native_owner()
            port = guarded.GuardedNativeReviewPort(
                fixture.route, fixture.profile.fingerprint(), self.forbidden, self.forbidden, core_pool_owner=owner,
            )
            sender = await guarded.reserve_guarded_native_review(
                fixtures.publication, fixture.stage, fixture.choice, reservation, port,
            )

            def retain(fields):
                fixture.save_settlement(intent | {"guarded_review_request": fields})

            with patch.object(pool_owner, "_retain_handoff_original", side_effect=pause_before_marker):
                await sender.invoke(fixture.model_call(retain))

        pid = os.fork()
        if pid == 0:
            os.close(ready_read)
            os.close(exit_write)
            signal.alarm(15)
            try:
                asyncio.run(original_owner())
            except BaseException:
                traceback.print_exc()
                os._exit(1)
            os._exit(0)
        os.close(ready_write)
        os.close(exit_read)
        stopped = False

        def stop():
            nonlocal stopped
            if not stopped:
                stopped = True
                os.close(exit_write)
                _, status = os.waitpid(pid, 0)
                self.assertEqual(os.waitstatus_to_exitcode(status), 73)

        self.addCleanup(stop)
        with os.fdopen(ready_read, "rb") as ready:
            ticks = int(ready.read().decode() or 0)
        self.assertGreater(ticks, 0, "Native setup failed before the durable admission boundary")
        retained = fixtures.publication.read(fixture.workspace, SETTLEMENT)
        raw = retained["guarded_review_request"]
        request = guarded.GuardedNativeReviewRequest(**(raw | {"turn": TurnKey(**raw["turn"])}))
        return request, retained, pid, ticks, stop

    def load_broker(self, *, retire):
        fixture = self.fixture
        renderer = fixtures.load_module("current_review_retirement_renderer", RENDERER)
        path = fixture.root / ("retirement_broker.py" if retire else "normal_broker.py")
        path.write_bytes(renderer.render_broker(
            BROKER_SOURCE.read_bytes(), retirement_only=retire,
            typed_config_path="/etc/uif/ordinary-uif1348/fixture-review-policy.json",
            typed_config_sha256=digest(self.broker_config()),
        ))
        name = "_certified_retirement_broker" if retire else "_certified_retirement_observer"
        spec = importlib.util.spec_from_file_location(name, path)
        broker = importlib.util.module_from_spec(spec)
        sys.modules[name] = broker
        self.addCleanup(sys.modules.pop, name)
        spec.loader.exec_module(broker)
        directory = broker._dir
        regular = broker._regular

        def fixture_dir(path, owner, forbidden):
            if Path(path).is_relative_to(fixture.root) and owner == 0:
                owner = os.getuid()
            return directory(path, owner, forbidden)

        def fixture_regular(fd, owner, forbidden):
            path = Path(os.readlink(f"/proc/self/fd/{fd}"))
            if path.is_relative_to(fixture.root) and owner == 0:
                owner = os.getuid()
            return regular(fd, owner, forbidden)

        class ReadOnlyProcessOS:
            def __getattr__(_self, name):
                if name in {"fork", "forkpty", "kill", "killpg", "posix_spawn", "posix_spawnp", "system"}:
                    return self.forbidden
                return getattr(os, name)

        database = fixture.trust.pool_root / "state.sqlite"
        self.enterContext(patch.object(broker, "_dir", side_effect=fixture_dir))
        self.enterContext(patch.object(broker, "_regular", side_effect=fixture_regular))
        if retire:
            dir_info = broker._retirement_dir_info

            def fixture_dir_info(fd, owner, forbidden):
                path = Path(os.readlink(f"/proc/self/fd/{fd}"))
                if path.is_relative_to(fixture.root) and owner == 0:
                    owner = os.getuid()
                return dir_info(fd, owner, forbidden)

            self.enterContext(patch.object(broker, "_retirement_dir_info", side_effect=fixture_dir_info))
        self.enterContext(patch.object(broker, "os", ReadOnlyProcessOS()))
        self.enterContext(patch.object(broker, "_kill", side_effect=self.forbidden))
        self.enterContext(patch.object(broker, "_clone_into", side_effect=self.forbidden))
        self.enterContext(patch.object(
            broker, "_ordinary_native_pool", side_effect=lambda cfg, path:
                cfg["controller_uid"] == 879 and path == database,
        ))
        return broker, sha256(path.read_bytes()).hexdigest()

    def broker_config(self):
        fixture = self.fixture
        return {
            "controller_uid": 879, "controller_gid": 879,
            "controller_root": str(fixture.slots),
            "operation_locks": str(fixture.trust.operation_root),
            "pool_database": str(fixture.trust.pool_root / "state.sqlite"),
            "cgroup_root": str(self.cgroup_root),
            "ordinary_review": {"profile_sha256": fixture.profile.fingerprint(),
                                "role_policy_sha256": fixture.profile.role_policy_sha256},
            "roles": {"review": {}},
        }

    def start_passive_transport(self, owner, *, lose_ack=False):
        fixture = self.fixture
        transport = sockets.CurrentCoreReviewTransportTest()
        transport.fixture = fixture
        transport.enterContext = self.enterContext
        transport.addAsyncCleanup = self.addAsyncCleanup
        transport.role_uid = ContextVar("retirement_fixture_role", default=1000)
        transport.pairs, transport.refusals = set(), []
        transport.install_disposable_roles()
        fixture.custody.directory.mkdir(mode=0o700)
        profile = fixture.profile.fingerprint()
        release = "6" * 64
        self.enterContext(patch.dict(sys.modules, {"uif.ordinary_guarded_stock_child": stock_child}))
        pool_path, pool_listener = transport.listener("retire-pool.sock")
        guard_path, guard_listener = transport.listener("retire-guard.sock")
        review_path, review_listener = transport.listener("retire-review.sock")
        normal, normal_pin = self.load_broker(retire=False)
        retirement, retirement_pin = self.load_broker(retire=True)
        policy = self.broker_config()
        calls = []

        def invoke_helper(broker, action, slot):
            self.assertEqual(transport.role_uid.get(), 879)
            calls.append((action, slot))
            reply = broker._handle(policy, action, slot, typed_only=True)
            return {"schema": broker.SCHEMA, **(reply if type(reply) is dict else asdict(reply))}

        def ordinary_observe(helper, action, slot):
            self.assertEqual(helper.sha256, normal_pin)
            self.assertEqual(action, "observe")
            return invoke_helper(normal, action, slot)

        def retire(helper, slot):
            self.assertEqual(helper.sha256, retirement_pin)
            reply = invoke_helper(retirement, "retire", slot)
            if lose_ack:
                raise OSError("lost helper response after the durable no-fork terminal")
            return reply

        self.enterContext(patch.object(TypedRoleHelper, "call", new=ordinary_observe))
        self.enterContext(patch.object(controller.ReviewRetirementHelper, "retire", new=retire))
        native = pool.bind_current_native_pool_review_ingress(
            release_sha256=release, profile_sha256=profile, core_owner=owner, core_route=fixture.route,
            enable_retirement=True,
        )
        guard = controller.bind_current_controller_host(
            helper=TypedRoleHelper(fixture.root / "ordinary-helper", normal_pin, 879),
            pool_endpoint=OwnerEndpoint(pool_path, 1000), release_sha256=release, profile_sha256=profile,
            role_policy_sha256=fixture.profile.role_policy_sha256,
            retirement_helper=controller.ReviewRetirementHelper(fixture.root / "retirement-helper", retirement_pin),
        )
        transport.start(lambda: transport.serve(pool_listener, native), uid=1000)
        transport.start(lambda: transport.serve(guard_listener, guard, synchronous=True), uid=879)
        self.enterContext(patch.object(reviewer, "REVIEW_SOCKET", review_path))
        self.enterContext(patch.object(
            reviewer, "open_enrolled_listener", return_value=nullcontext(review_listener),
        ))

        async def run_reviewer():
            await reviewer.run_foo_current_guarded_review(
                fixture.custody, profile, reviewer_account_sha256=fixture.route.account_sha256,
                host_runner=object(), guard_endpoint=OwnerEndpoint(guard_path, 879),
                release_sha256=release, timeout_seconds=5, enable_retirement=True,
            )

        transport.start(run_reviewer, uid=883)
        port = guarded.bind_guarded_native_review_site_port(
            fixture.route, profile, timeout_seconds=5, core_pool_owner=owner, enable_retirement=True,
        )
        return port, calls, retirement

    async def resume_core(self, port, retained):
        fixture = self.fixture
        core = fixture.core
        attempt = fixture.attempt
        attempt.settlement_record = retained
        attempt.workspace_path = str(fixture.workspace)
        core._tasks[fixture.issue.id] = asyncio.current_task()
        core._issue_state_runs = {fixture.issue.id: fixture.stage.run}
        core._issue_current_state = {fixture.issue.id: fixture.stage.stage}
        core._settlement_path = lambda _: fixture.workspace
        core._publish_run_report = self.forbidden
        core._handle_retry = self.forbidden
        core.cfg.agent = SimpleNamespace(max_retry_backoff_ms=60_000)
        core._workflow_name_for = lambda _: "fixture"
        core._retry_timers = {}
        core.retry_attempts = {}
        core._last_session_ids = {}
        core._last_completed_at = {}
        attempt.started_at = None
        attempt.session_id = None
        for original, total in (
            ("input_tokens", "total_input_tokens"), ("output_tokens", "total_output_tokens"),
            ("cache_creation_tokens", "total_cache_creation_tokens"),
            ("cache_read_tokens", "total_cache_read_tokens"), ("total_tokens", "total_tokens"),
            ("cost_usd", "total_cost_usd"), ("tool_call_count", "total_tool_calls"),
        ):
            setattr(attempt, original, 0)
            setattr(core, total, 0)
        for method in ("_save_settlement", "_on_worker_exit", "_finish_worker_bookkeeping",
                       "_release_slot", "_schedule_retry"):
            setattr(core, method, getattr(fixtures.Orchestrator, method).__get__(core))

        class SettlementContinuation:
            _resume_settlement = fixtures.Orchestrator._resume_settlement

        runtime = SimpleNamespace(Orchestrator=SettlementContinuation)
        guarded.install_guarded_review_recovery(runtime, fixtures.publication, port)
        try:
            recovered = await SettlementContinuation._resume_settlement(core, fixture.issue, attempt)
            return recovered, list(core.retry_attempts.values())
        finally:
            # Observe installed native retry scheduling, without dispatch.
            for timer in core._retry_timers.values():
                timer.cancel()

    async def test_dead_process_retirement_settles_same_original_after_lost_helper_reply(self):
        from stokowski.models import RunAttempt

        fixture = self.fixture
        request, retained, pid, ticks, stop = self.start_original_process()
        original = request.original()
        owner = self.native_owner()
        runner = owner.lookup_core_review(request, route=fixture.route)
        self.assertEqual(runner["lease_id"], "ordinary-review-" + original)
        slot = fixture.slots / runner["slot"]
        generation_path = slot / "core-owner-generation.json"
        proof_path = slot / "core-owner-retirement.json"
        generation = decode(generation_path.read_bytes())
        identity = generation["owner"]
        self.assertEqual((identity["pid"], identity["start_ticks"]), (pid, ticks))
        self.assertEqual(identity["pid_namespace"], Path(f"/proc/{pid}/ns/pid").stat().st_ino)
        self.assertEqual(identity["boot_id"], Path("/proc/sys/kernel/random/boot_id").read_text().strip())
        self.assertFalse((fixture.records / (original + ".core-admitted")).exists())
        with self.assertRaises(Hold):
            owner.retire_core_review(request, route=fixture.route)
        self.assertFalse(proof_path.exists())
        self.assertFalse((slot / ".role-helper").exists())
        stop()
        self.assertFalse(Path(f"/proc/{pid}").exists())

        with self.assertRaises(Hold):
            owner.retire_core_review(
                request, route=replace(fixture.route, credential_epoch_sha256="9" * 64),
            )
        core_record = fixture.records / (original + ".core-review")
        core_raw = core_record.read_bytes()
        core = decode(core_raw)
        legacy = {key: value for key, value in core.items() if key != "generation_sha256"}
        variants = (
            (core_record, core_raw, legacy | {"schema": "uif.current-core-pool-review/1"}, True),
            (core_record, core_raw,
             core | {"runner_request": runner | {"slot": "a" * 64}}, False),
            (generation_path, generation_path.read_bytes(), generation | {
                "owner": identity | {"start_ticks": ticks + 1},
            }, False),
        )
        for path, original_bytes, damaged, legacy_record in variants:
            try:
                path.write_bytes(wire(damaged))
                if legacy_record:
                    self.assertIsNone(owner.retire_core_review(request, route=fixture.route))
                else:
                    with self.assertRaises(Hold):
                        owner.retire_core_review(request, route=fixture.route)
                self.assertFalse(proof_path.exists())
            finally:
                path.write_bytes(original_bytes)

        port, calls, _ = self.start_passive_transport(owner, lose_ack=True)
        async def lose_native_reply(candidate):
            self.assertTrue(await port.retire_unstarted(candidate))
            raise UnconfirmedTurn("disposable final reply lost")

        recovered, retries = await self.resume_core(replace(port, retire_unstarted=lose_native_reply), retained)
        self.assertFalse(recovered)
        self.assertEqual(retries, [])
        self.assertEqual(fixtures.publication.read(fixture.workspace, SETTLEMENT), retained)
        event_count = len(fixture.events())

        original_comments = fixture.core._publication_comments

        async def move_comments_after_retirement(candidate):
            retired = await port.retire_unstarted(candidate)

            async def changed_comments(issue_id):
                comments = await original_comments(issue_id)
                return [*comments, {"id": "fixture-drift", "body": "Changed after no-fork read",
                                    "createdAt": "2026-12-06T00:00:00Z",
                                    "updatedAt": "2026-12-06T00:00:00Z"}]

            fixture.core._publication_comments = changed_comments
            return retired

        try:
            recovered, retries = await self.resume_core(
                replace(port, retire_unstarted=move_comments_after_retirement), retained,
            )
        finally:
            fixture.core._publication_comments = original_comments
        self.assertFalse(recovered)
        self.assertEqual(retries, [])
        self.assertEqual(fixtures.publication.read(fixture.workspace, SETTLEMENT), retained)
        self.assertEqual(len(fixture.events()), event_count)

        async def move_claim_after_retirement(candidate):
            retired = await port.retire_unstarted(candidate)
            fixture.core.running[fixture.issue.id] = SimpleNamespace()
            return retired

        try:
            recovered, retries = await self.resume_core(
                replace(port, retire_unstarted=move_claim_after_retirement), retained,
            )
        finally:
            fixture.core.running[fixture.issue.id] = fixture.attempt
        self.assertFalse(recovered)
        self.assertEqual(retries, [])
        self.assertEqual(fixtures.publication.read(fixture.workspace, SETTLEMENT), retained)
        self.assertEqual(len(fixture.events()), event_count)

        recovered, retries = await self.resume_core(port, retained)
        self.assertTrue(recovered)
        self.assertEqual(len(retries), 1)
        self.assertEqual(retries[0].attempt, fixture.stage.attempt + 1)
        self.assertTrue(retries[0].native_claim)
        self.assertEqual(retries[0].native_context,
                         ("fixture", fixture.stage.stage, fixture.stage.run, fixture.stage.scope_sha256))
        self.assertNotIn(fixture.issue.id, fixture.core.running)
        self.assertNotIn(fixture.issue.id, fixture.core._tasks)
        self.assertNotIn(fixture.issue.id, fixture.core._slot_held)
        self.assertEqual(calls.count(("retire", runner["slot"])), 1)
        self.assertTrue(all(action in {"observe", "retire"} for action, _ in calls))
        self.assertEqual(decode(proof_path.read_bytes())["retired_by"]["pid"], os.getpid())
        self.assertIsNone(owner.lookup_active_core_review(request, route=fixture.route))
        self.assertFalse((fixture.records / (original + ".core-admitted")).exists())
        witness = slot / ".role-helper"
        terminal = decode((witness / "terminal.json").read_bytes())
        self.assertEqual(terminal["state"], "refused-before-fork")
        self.assertEqual(terminal["request"], runner["launch_sha256"])
        self.assertIsNone(terminal["cgroup"])
        self.assertIsNone(terminal["pid"])
        self.assertFalse((self.cgroup_root / ("uif-" + runner["slot"])).exists())
        self.assertIsNone(await port.observe(request))
        self.assertEqual([event for event in fixture.events() if not event[1].startswith("admission_policy:")],
                         [(runner["lease_id"], "admitted"), (runner["lease_id"], "reconciled_failed")])
        settled = fixtures.publication.read(fixture.workspace, SETTLEMENT)
        self.assertEqual(settled["phase"], RETRY_READY)
        self.assertEqual(settled["guarded_review_request"], retained["guarded_review_request"])
        self.assertEqual(settled["guarded_review_no_fork_sha256"], digest(terminal))
        self.assertEqual(settled["provider_outcome"], "not-invoked")
        self.assertNotIn("result_text", settled)
        self.assertFalse((fixture.workspace / fixtures.publication.RECORD).exists())
        self.assertEqual(list(fixture.custody.directory.iterdir()), [])

        # Restart from the durable marker before the in-process retry fires.
        fixture.attempt = RunAttempt(
            fixture.issue.id, fixture.issue.identifier, attempt=fixture.stage.attempt,
            state_name=fixture.stage.stage, status="settling",
        )
        fixture.core.running[fixture.issue.id] = fixture.attempt
        fixture.core._slot_held.add(fixture.issue.id)
        recovered, restarted = await self.resume_core(port, settled)
        self.assertTrue(recovered)
        self.assertEqual([entry.attempt for entry in restarted], [retries[0].attempt])
        self.assertEqual(fixtures.publication.read(fixture.workspace, SETTLEMENT), settled)
        self.assertEqual(calls.count(("retire", runner["slot"])), 1)

        for changed in ("unavailable", "candidate", "base", "human_context_sha256", "superseded"):
            with self.subTest(changed=changed):
                await self.run_successor(port, owner, request, restarted[0].attempt, changed=changed)
        await self.run_successor(port, owner, request, restarted[0].attempt)

    async def test_certified_retirement_holds_for_existing_cgroup_or_racing_witness(self):
        fixture = self.fixture
        request, retained, _, _, stop = self.start_original_process()
        stop()
        owner = self.native_owner()
        runner = owner.retire_core_review(request, route=fixture.route)
        slot_id = runner["slot"]
        slot = fixture.slots / slot_id
        witness = slot / ".role-helper"
        cgroup = self.cgroup_root / ("uif-" + slot_id)
        broker, _ = self.load_broker(retire=True)
        self.enterContext(patch.dict(sys.modules, {"uif.ordinary_guarded_stock_child": stock_child}))
        policy = self.broker_config()
        events = fixture.events()

        moved = slot.with_name(slot_id + "-original")
        slot.rename(moved)
        try:
            shutil.copytree(moved, slot)
            with self.assertRaises(broker.LaunchHold):
                broker._handle(policy, "retire", slot_id, typed_only=True)
            self.assertFalse(witness.exists())
        finally:
            shutil.rmtree(slot)
            moved.rename(slot)

        cgroup.mkdir(mode=0o700)
        (cgroup / "cgroup.procs").write_text("123\n")
        (cgroup / "cgroup.events").write_text("populated 1\n")
        self.assertEqual(broker._handle(policy, "retire", slot_id, typed_only=True).state, "uncertain")
        self.assertFalse(witness.exists())
        (cgroup / "cgroup.procs").unlink()
        (cgroup / "cgroup.events").unlink()
        cgroup.rmdir()

        witness.mkdir(mode=0o700)
        self.assertEqual(broker._handle(policy, "retire", slot_id, typed_only=True).state, "uncertain")
        self.assertFalse((witness / "terminal.json").exists())
        witness.rmdir()

        publish_retirement = broker._publish_retirement
        race = []

        def start_wins_publication(directory, bound, uid):
            # The same broker's normal reservation claims the slot first.
            # The real RENAME_NOREPLACE must leave its witness intact.
            broker._publish_reservation(witness, broker._reservation(bound))
            race.append((witness / "reservation.json").read_bytes())
            publish_retirement(directory, bound, uid)

        with patch.object(broker, "_publish_retirement", side_effect=start_wins_publication):
            held = broker._handle(policy, "retire", slot_id, typed_only=True)
        self.assertIn(held.state, {"prepared", "uncertain"})
        self.assertEqual(race, [(witness / "reservation.json").read_bytes()])
        self.assertFalse((witness / "terminal.json").exists())
        self.assertFalse((witness / "cancel.json").exists())

        # Represent an already released worker in the disposable containment
        # witness. Observe it using this test process's real kernel identity.
        cgroup.mkdir(mode=0o700)
        (cgroup / "cgroup.procs").write_text(f"{os.getpid()}\n")
        (cgroup / "cgroup.events").write_text("populated 1\n")
        started = {
            "request": runner["launch_sha256"], "pid": os.getpid(), "start_ticks": broker._start_ticks(os.getpid()),
            "boot": broker._boot(), "cgroup": broker._cgroup_id(cgroup),
            "namespaces": broker._namespace_ids(os.getpid()), "isolation": broker.ATTEMPT_ISOLATION,
        }
        broker._create(witness / "started.json", started)
        broker._create(witness / "released.json", {
            "request": started["request"], "started_sha256": digest(started),
        })
        self.assertEqual(broker._handle(policy, "retire", slot_id, typed_only=True).state, "running")
        self.assertFalse((witness / "terminal.json").exists())
        self.assertFalse((witness / "cancel.json").exists())
        self.assertEqual(fixture.events(), events)
        self.assertEqual(fixtures.publication.read(fixture.workspace, SETTLEMENT), retained)
        self.assertIsNone(owner.read_core_no_fork_terminal(request, route=fixture.route))

    async def run_successor(self, port, owner, prior, next_attempt, *, changed=None):
        """Run the installed review worker and actual guarded reservation without a model."""
        from stokowski import orchestrator as runtime
        from stokowski.models import RunAttempt

        fixture = self.fixture
        core = fixture.core
        issue = fixture.issue
        publication = fixtures.publication
        marker_path = fixture.workspace / SETTLEMENT
        marker_raw = marker_path.read_bytes()
        checkpoint_path = fixture.workspace / publication.BINDING
        checkpoint_before = checkpoint_path.read_bytes()
        attempt = RunAttempt(issue.id, issue.identifier, attempt=next_attempt, state_name=fixture.stage.stage)
        core.running[issue.id] = attempt
        core._tasks[issue.id] = asyncio.current_task()
        core._slot_held.add(issue.id)
        core.cfg.claude = SimpleNamespace(permission_mode="plan")
        core.cfg.hooks = SimpleNamespace(before_run=None, after_run=None)
        core.cfg.workspace = SimpleNamespace(resolved_root=lambda: fixture.workspace.parent)
        core.cfg.agent_env = dict
        core.cfg.linear_states = SimpleNamespace(todo=None)
        core._states_for = lambda _: {fixture.stage.stage: SimpleNamespace(
            publication={"role": "review"}, runner="codex", hooks=None, admission_review=False,
        )}
        core._observe_terminal = lambda *_args, **_kw: False
        core._render_prompt_async = AsyncMock(return_value="Disposable native review")
        core._on_agent_event = self.forbidden
        core._on_child_pid = self.forbidden
        core._announce_state = self.forbidden
        publish_report = AsyncMock(side_effect=self.forbidden)
        hold_input = AsyncMock(side_effect=self.forbidden)

        saves = []
        save_publication = publication.save

        def record_save(path, relative, record):
            if path == fixture.workspace and relative == SETTLEMENT:
                before = marker_path.read_bytes()
                save_publication(path, relative, record)
                saves.append((before, marker_path.read_bytes()))
            else:
                save_publication(path, relative, record)

        captures = []
        submitted = []
        fresh_invocation = "4" * 32
        superseding = wire({"kind": "fixture-new-owner", "attempt": next_attempt + 1})
        competing_attempt = SimpleNamespace(state_name=fixture.stage.stage, attempt=next_attempt + 1)

        async def observe(request):
            durable = publication.read(fixture.workspace, SETTLEMENT)
            self.assertEqual(durable["guarded_review_request"], asdict(request))
            return guarded.GuardedNativeReviewState.PENDING if submitted else None

        async def submit(request, _prompt):
            durable = publication.read(fixture.workspace, SETTLEMENT)
            self.assertEqual(durable["guarded_review_request"], asdict(request))
            submitted.append(request)
            raise OSError("disposable next reviewer acknowledgement lost")

        sender_port = guarded.GuardedNativeReviewPort(
            fixture.route, fixture.profile.fingerprint(), submit, observe,
            core_pool_owner=owner, retire_unstarted=port.retire_unstarted,
        )

        async def select(stage, capture):
            self.assertEqual(marker_path.read_bytes(), marker_raw)
            review = await capture()
            captures.append(review)
            if changed not in {None, "superseded"} or review is None:
                return None
            self.assertEqual(review.retry_settlement_json, marker_raw)
            self.assertEqual(sha256(review.author_settlement_json).hexdigest(), prior.author_settlement_sha256)
            self.assertEqual(json.loads(review.author_settlement_json), fixture.author)
            self.assertNotEqual(review.checkpoint_json, checkpoint_before)
            choice = fixture.choice
            observation = choice.observation
            selected = replace(observation.request, operation_id=fresh_invocation, source_sha256=
                               sha256(json.dumps(json.loads(review.checkpoint_json), sort_keys=True).encode()).hexdigest())
            choice = replace(choice, observation=replace(observation, request=selected))
            sender = await guarded.reserve_guarded_native_review(
                publication, stage, choice, review, sender_port,
            )
            self.assertIsNotNone(sender)
            if changed == "superseded":
                core.running[issue.id] = competing_attempt
                marker_path.write_bytes(superseding)
            return replace(sender, selected_route=fixture.route)

        installed_checkpoint = publication.checkpoint
        installed_git = publication.git

        def disposable_remote(path, *args):
            if args == ("ls-remote", "--exit-code", "origin", "refs/heads/develop"):
                return installed_git(path, "ls-remote", "--exit-code", str(fixture.root / "origin.git"),
                                     "refs/heads/develop")
            return installed_git(path, *args)

        def checkpoint(*args, **kwargs):
            binding = installed_checkpoint(*args, **kwargs)
            if changed in {"candidate", "base", "human_context_sha256"}:
                value = "different-base" if changed == "base" else "9" * len(binding[changed])
                publication.save(fixture.workspace, publication.BINDING, binding | {changed: value})
            return binding

        with ExitStack() as patching:
            # Capture every class method the composition changes so each
            # subcase starts with the installed native methods. Observe effects
            # below the prologue wrappers, never from an instance shadow.
            original_methods = {
                name: getattr(runtime.Orchestrator, name)
                for name in ("_run_worker", "_resume_settlement", "_save_settlement", "_on_worker_exit",
                             "_publish_run_report", "_hold_prelaunch_input")
            }
            for name, method in original_methods.items():
                patching.enter_context(patch.object(runtime.Orchestrator, name, method))
            patching.enter_context(patch.object(
                runtime.Orchestrator, "_guarded_review_retry_author", None, create=True,
            ))
            patching.enter_context(patch.object(runtime.Orchestrator, "_publish_run_report", publish_report))
            patching.enter_context(patch.object(runtime.Orchestrator, "_hold_prelaunch_input", hold_input))
            patching.enter_context(patch.object(publication, "save", side_effect=record_save))
            patching.enter_context(patch.object(runtime, "run_turn", AsyncMock(side_effect=self.forbidden)))
            patching.enter_context(patch.object(
                runtime, "ensure_workspace", AsyncMock(return_value=SimpleNamespace(path=fixture.workspace)),
            ))
            patching.enter_context(patch.object(
                runtime, "merge_state_config", return_value=(core.cfg.claude, core.cfg.hooks),
            ))
            patching.enter_context(patch.object(publication, "git", side_effect=disposable_remote))
            patching.enter_context(patch.object(publication, "checkpoint", side_effect=checkpoint))
            guarded.install_guarded_review_recovery(runtime, publication, port)
            self.assertTrue(runtime.Orchestrator._run_worker._certified_review_prologue)
            install_provider_runner(runtime, publication, self.forbidden, reserve_review=select)
            for name in ("_save_settlement", "_publish_run_report", "_on_worker_exit",
                         "_hold_prelaunch_input", "_guarded_review_retry_author"):
                method = getattr(runtime.Orchestrator, name)
                patching.enter_context(patch.object(core, name, method.__get__(core), create=True))
            await runtime.Orchestrator._run_worker(core, issue, attempt)
        for name, method in original_methods.items():
            self.assertIs(getattr(runtime.Orchestrator, name), method)

        publish_report.assert_not_awaited()
        hold_input.assert_not_awaited()
        if changed is not None:
            if changed in {"unavailable", "superseded"}:
                self.assertEqual(len(captures), 1)
                self.assertIsNotNone(captures[0])
            else:
                self.assertFalse(any(review is not None for review in captures))
            self.assertEqual(submitted, [])
            if changed == "superseded":
                self.assertIs(core.running[issue.id], competing_attempt)
                self.assertEqual(marker_path.read_bytes(), superseding)
                self.assertEqual(saves, [])
                marker_path.write_bytes(marker_raw)
            else:
                self.assertEqual(marker_path.read_bytes(), marker_raw)
                self.assertEqual(attempt.status, "settling")
            binding = json.loads(checkpoint_before)
            fixture_git = publication.git
            fixture_git(fixture.workspace, "switch", binding["branch"])
            checkpoint_path.write_bytes(checkpoint_before)
            return

        self.assertEqual(len(submitted), 1, attempt.error)
        request = submitted[0]
        self.assertEqual(request.turn, replace(prior.turn, attempt=next_attempt, invocation=fresh_invocation))
        self.assertEqual(request.author_session_id, prior.author_session_id)
        self.assertEqual(request.author_settlement_sha256, prior.author_settlement_sha256)
        self.assertEqual(request.candidate, prior.candidate)
        self.assertNotEqual(request.checkpoint_sha256, prior.checkpoint_sha256)
        self.assertNotEqual(request.prompt_sha256, prior.prompt_sha256)
        self.assertEqual(saves[0][0], marker_raw)
        self.assertEqual(decode(saves[0][1])["guarded_review_request"], asdict(request))
        self.assertEqual(decode(saves[0][1])["provider_intent"]["invocation"], fresh_invocation)
        self.assertEqual(decode(saves[0][1])["phase"], "report-unknown")
        self.assertEqual(attempt.status, "settling")
        self.assertNotIn("guarded_review_retry", publication.read(fixture.workspace, SETTLEMENT))
        self.assertFalse((fixture.workspace / publication.RECORD).exists())
        row = next(row for row in owner.pool_class(fixture.trust.pool_root, fixture.trust.capacity).status()
                   if row["id"] == "ordinary-review-" + request.original())
        self.assertEqual(row["status"], "running")
        self.assertEqual(row["binding"]["head"], prior.candidate)
        self.addCleanup(owner._release_fence, request.original())
