"""Exercise the actual coordinator scheduler without external accounts."""

import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from io import StringIO
from threading import Barrier, Event
from unittest.mock import patch

from test_engine import DeliveryFixtures

from uif.capacity import SLOTS, SandboxBudget
from uif.engine import Engine, Hold, Journal
from uif.parallel import DeliveryPool
from uif.worker import _ACCOUNT, CapacityError, _reserve

# Ordinary candidate checks may themselves be running inside 64 workers.
# Exercise all slots explicitly in the independent qualification environment.
WIDTH = SLOTS if os.environ.get("UIF_TEST_FULL_CAPACITY") == "1" else 4


class ParallelTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("uif.parallel.SLOTS", WIDTH))
        self.enterContext(patch("uif.worker.SLOTS", WIDTH))
        self.enterContext(redirect_stdout(StringIO()))
        fx = self.fx = DeliveryFixtures()
        self.j = Journal(
            self.enterContext(tempfile.TemporaryDirectory()), fx.config, bootstrap=True
        )
        self.addCleanup(lambda: self.j.close())
        self.j.activate(fx.snapshot())
        fx.now += timedelta(seconds=1)
        self.builds = self.enterContext(ThreadPoolExecutor(max_workers=SLOTS))
        self.engine = Engine(
            self.j, fx.config, fx, fx, fx.build, fx.destination, executor=self.builds
        )
        self.pool = DeliveryPool(self.engine)
        self.addCleanup(self.pool.close)

    def settle(self):
        for future in list(self.pool.pending.values()):
            future.result(timeout=20)

    def retirements(self):
        return [
            json.loads(body)
            for (body,) in self.j.db.execute(
                "select data from events where json_extract(data,'$.stage')='lane_retirement' order by seq"
            )
        ]

    def test_priority_does_not_override_holds_or_consume_the_next_slot(self):
        from uif.tracker import LinearClient

        fx = self.fx
        client = LinearClient("fixture")
        ids = [fx.add_issue(number=n + 1) for n in range(3)]
        low, high, urgent = ids
        for uid in ids:
            fx.issues[uid]["created_at"] = fx.issues[uid]["created_at"].replace("+00:00", "Z")
        fx.issues[urgent]["labels"] = ["hold delivery"]
        rows = [
            dict(id=uid, createdAt=fx.issues[uid]["created_at"], team={"id": fx.binding["team_id"]},
                 project={"id": fx.binding["project_id"]}, priority=priority)
            for uid, priority in zip(ids, (4, 2, 1), strict=True)
        ]
        with patch.object(client, "_issues", return_value=rows), \
                patch.object(fx, "list_created", client.list_created), patch("uif.parallel.SLOTS", 1):
            self.pool.tick()
            self.settle()
            waiting = self.j.active()
            self.assertEqual([op["id"] for op in waiting], [urgent, high, low])
            self.assertEqual(waiting[0]["error"], "Hold")
            self.assertTrue(all(op["attempt"] == 0 for op in waiting))
            self.pool.tick()
            self.settle()
            self.assertEqual([op["attempt"] for op in self.j.active()], [0, 1, 0])
            self.assertEqual(len(self.pool.lanes), 1)

    def test_capacity_and_continuing_intake_during_builds(self):
        self.assertEqual(SLOTS, 64)
        ids = [self.fx.add_issue(number=i + 1) for i in range(WIDTH + 1)]
        started, release = Barrier(WIDTH + 1), Event()

        def build(op, text):
            started.wait(timeout=15)
            self.assertTrue(release.wait(timeout=15))
            return self.fx.build(op, text)

        self.engine.build = build
        try:
            self.pool.tick()
            self.settle()
            started.wait(timeout=15)
            self.assertEqual(len(self.pool.lanes), WIDTH)
            active = self.j.active()
            self.assertEqual(sum(op["attempt"] for op in active), WIDTH)
            self.assertEqual(active[-1]["stage"], "new")
            self.assertEqual(len({x["op"] for x in active}), WIDTH + 1)
            canceled = next(op for op in active if op["id"] == ids[0])
            self.fx.issues[ids[0]]["state_id"] = self.fx.binding["states"]["canceled"]
            self.pool.tick()
            self.settle()
            self.assertEqual(len(self.j.active()), WIDTH)
            self.assertEqual(
                sum(l.running[2].is_set() for l in self.pool.lanes.values()), 1
            )
            self.assertIn(canceled["op"], self.pool.lanes)
            self.assertEqual(self.retirements(), [])
        finally:
            release.set()
        self.builds.shutdown()
        self.assertEqual(
            self.j.db.execute("select count(*) from builds").fetchone()[0], WIDTH - 1
        )
        self.engine.build = self.fx.build
        self.engine.executor = self.enterContext(ThreadPoolExecutor(max_workers=SLOTS))
        self.pool.tick()
        self.settle()
        self.assertEqual(self.j.active()[-1]["attempt"], 1)
        self.assertEqual(
            sum(op["stage"] == "review" for op in self.j.active()), WIDTH - 1
        )
        retired, = self.retirements()
        self.assertEqual(retired["operation"], canceled["op"])
        self.assertEqual(retired["issue"], ids[0])
        self.assertEqual(retired["attempt"], 1)
        self.assertEqual(retired["terminal_stage"], "canceled")
        self.assertNotIn("invocation", retired)
        self.assertNotIn(canceled["op"], self.pool.lanes)
        self.assertNotIn(canceled["op"], self.pool.pending)

    def test_revised_pr_base_stage_at_capacity(self):
        ids = {self.fx.add_issue(number=i + 1) for i in range(WIDTH)}
        self.fx.checks_pending = True
        gate = Barrier(WIDTH, timeout=25)
        entered = set()
        step = Engine.step

        def synchronized(lane, op):
            if op["stage"] == "refresh_base":
                entered.add(op["id"])
                gate.wait()
            return step(lane, op)

        with patch.object(Engine, "step", synchronized):
            for cycle in range(2):
                for _ in range(3):
                    self.pool.tick()
                    self.settle()
                    for lane in self.pool.lanes.values():
                        if lane.running:
                            lane.running[1].result(timeout=25)
                for op in self.j.active():
                    self.assertEqual(op["stage"], "merge")
                    op["retry_at"] = 0
                    self.j.save(op)
                if not cycle:
                    self.fx.integration_tip = "b" * 40
        self.assertEqual(entered, ids)
        self.assertEqual(len(self.fx.prs), WIDTH)

    def test_duplicate_claim_is_atomic_while_distinct_scope_still_builds(self):
        fx = self.fx
        ids = [fx.add_issue(number=i + 1) for i in range(3)]
        for issue in ids:
            fx.issues[issue]["title"] = "Update the recovery section in README.md"
        fx.issues[ids[1]]["description"] = fx.issues[ids[0]]["description"]
        stage = Barrier(3, timeout=10)
        claim = self.j.claim

        def race(original):
            stage.wait()
            return claim(original)

        with patch.object(self.j, "claim", side_effect=race):
            self.pool.tick()
            self.settle()
        for lane in self.pool.lanes.values():
            if lane.running:
                lane.running[1].result(timeout=10)
        collided, = (op for op in self.j.active() if op.get("error") == "DuplicateOutcome")
        self.assertIn(collided["id"], ids[:2])
        self.assertEqual(collided["stage"], "new")
        self.assertEqual(collided["effects"], {})
        self.assertEqual(collided["attempt"], 0)
        self.assertEqual(fx.issues[collided["id"]]["state_id"], fx.binding["states"]["todo"])
        self.assertEqual(set(fx.builds), set(ids) - {collided["id"]})
        self.assertEqual(fx.mutations, {"started": 2})

    def test_every_stage_at_capacity_with_recovery_and_no_duplicate_submission(self):
        ids = [self.fx.add_issue(number=i + 1, project=False) for i in range(WIDTH)]
        self.engine.invocation = "a" * 32
        # Synchronize actual stage entries, even the final common-base preflight.
        stages = (
            "new",
            "associate",
            "started",
            "build",
            "review",
            "push",
            "pr",
            "merge",
            "destination",
            "evidence",
            "done_write",
        )
        gates = {stage: Barrier(WIDTH, timeout=25) for stage in stages}
        entered = {stage: set() for stage in stages}
        ready, release = Barrier(WIDTH + 1, timeout=25), Event()
        step = Engine.step

        def synchronized(lane, op):
            stage = op["stage"]
            if stage == "review":
                ready.wait()
                self.assertTrue(release.wait(timeout=25))
            if stage == "build" and op.get("building"):
                return step(lane, op)
            entered[stage].add(op["id"])
            gates[stage].wait()
            return step(lane, op)

        with patch.object(Engine, "step", synchronized):
            self.pool.tick()
            self.settle()
            for lane in self.pool.lanes.values():
                lane.running[1].result(timeout=25)
            original = {op["id"]: op["op"] for op in self.j.active()}
            self.pool.close()
            self.j.close()
            # Reopen the real durable store under a fresh owner.
            self.j = Journal(self.j.root, self.fx.config)
            self.engine.j = self.j
            self.pool = DeliveryPool(self.engine)
            self.addCleanup(self.pool.close)
            self.pool.tick()
            self.settle()
            try:
                self.pool.tick()
                ready.wait()
                pending = self.pool.pending.copy()
                self.pool.tick()
                self.assertEqual(pending, self.pool.pending)
                self.assertEqual(len(pending), WIDTH)
            finally:
                release.set()
            self.settle()
        self.assertEqual(self.j.active(), [])
        for stage in stages:
            self.assertEqual(entered[stage], set(ids), stage)
        self.assertEqual(self.fx.builds, dict.fromkeys(ids, 1))
        self.assertEqual(set(self.fx.prs), set(original.values()))
        for effect in (
            "associate",
            "started",
            "review",
            "push",
            "pr",
            "merge",
            "evidence",
            "done",
        ):
            self.assertEqual(self.fx.mutations[effect], WIDTH, effect)
        self.assertEqual(self.retirements(), [])
        event = self.j.event

        def check_eviction(op, **fields):
            if fields["stage"] == "lane_retirement":
                self.assertNotIn(op["op"], self.pool.lanes)
                self.assertNotIn(op["op"], self.pool.pending)
            return event(op, **fields)

        with patch.object(self.j, "event", side_effect=check_eviction):
            self.pool.tick()
            self.pool.tick()
        retired = self.retirements()
        self.assertEqual(len(retired), WIDTH)
        self.assertEqual({row["issue"]: row["operation"] for row in retired}, original)
        for row in retired:
            self.assertEqual(row["outcome"], "retired")
            self.assertEqual(row["terminal_stage"], "done")
            self.assertEqual(row["generation"], self.j.generation)
            self.assertEqual(row["attempt"], 1)
            self.assertEqual(row["invocation"], self.engine.invocation)
            self.assertEqual(datetime.fromisoformat(row["at"]).tzinfo, UTC)

    def test_reduced_progress_projection_cannot_fail_or_fabricate_retirement(self):
        with patch.object(self.engine, "progress") as progress:
            for op in ({"op": "fixture"}, {"op": "fixture", "stage": "done"}):
                self.assertIsNone(self.pool._advance(self.engine, op))
                progress.assert_called_with([op])
        self.assertEqual(self.retirements(), [])

    def test_deferred_nonterminal_lane_eviction_does_not_record_retirement(self):
        issue = self.fx.add_issue()
        with patch.object(Engine, "step", side_effect=Hold):
            self.pool.tick()
            self.settle()
        self.pool.revoke()
        self.pool.tick()
        active, = self.j.active()
        self.assertEqual(active["id"], issue)
        self.assertEqual(active["error"], "Hold")
        self.assertNotIn(active["op"], self.pool.lanes)
        self.assertEqual(self.retirements(), [])

    def test_failed_retirement_record_does_not_stop_later_eviction(self):
        first = self.fx.add_issue(number=1)
        self.fx.issues[first]["project_id"] = self.fx.binding["team_id"]
        self.pool.tick()
        self.settle()
        self.assertEqual(self.retirements(), [])
        self.fx.now += timedelta(seconds=1)
        second = self.fx.add_issue(number=2)
        self.fx.issues[second]["project_id"] = self.fx.binding["team_id"]
        event = self.j.event

        def fail_first_retirement(op, **fields):
            if op.get("id") == first and fields["stage"] == "lane_retirement":
                raise OSError("fixture journal unavailable")
            return event(op, **fields)

        with (
            patch.object(self.j, "event", side_effect=fail_first_retirement),
            self.assertLogs("uif.parallel", level="WARNING") as logs,
        ):
            self.pool.tick()
            self.settle()
            self.pool.tick()
        self.assertIn("Lane retirement evidence unconfirmed", logs.output[0])
        retired, = self.retirements()
        self.assertEqual(retired["issue"], second)
        self.assertEqual(retired["terminal_stage"], "excluded")
        self.assertFalse(self.pool.lanes)

    def test_rate_limit_revokes_work_before_another_effect(self):
        from uif.tracker import LinearRateLimited

        self.fx.add_issue()

        def limit(op):
            raise LinearRateLimited("fixture")

        self.engine.step = limit
        self.pool.tick()
        with self.assertRaises(LinearRateLimited):
            self.settle()
        self.assertTrue(self.pool.revoked.is_set())
        with self.assertRaises(LinearRateLimited):
            self.pool.tick()
        self.assertFalse(self.fx.mutations)
        self.assertEqual(self.retirements(), [])

    def test_rollout_exit_preserves_another_operation_and_closes_admission(self):
        first = self.fx.add_issue()
        registered = Event()
        original = Engine.step

        def step(lane, op):
            if op["id"] != first:
                self.assertTrue(registered.wait(timeout=10))
                raise SystemExit(75)
            return original(lane, op)

        def slow_build(op, text):
            registered.set()
            self.assertTrue(self.engine.stopping.wait(timeout=10))
            return self.fx.build(op, text)

        self.fx.add_issue(number=2)
        self.engine.build = slow_build
        with patch.object(Engine, "step", step):
            self.pool.tick()
            with self.assertRaises(SystemExit):
                self.settle()
            self.assertTrue(self.engine.stopping.is_set())
            self.assertEqual(self.pool.exit.code, 75)
            self.pool.tick()
        self.pool.close()
        self.builds.shutdown()
        saved = self.j.active()[0]
        self.assertEqual(saved["id"], first)
        self.assertEqual(saved["stage"], "build")
        self.assertTrue(saved["effects"]["started"]["observed"])
        self.assertEqual(self.fx.mutations, {"started": 1})
        self.assertEqual(self.retirements(), [])
        self.j.close()
        self.j = Journal(self.j.root, self.fx.config)
        fx = self.fx
        successor = Engine(self.j, fx.config, fx, fx, fx.build, fx.destination)
        for _ in range(5):
            successor.tick()
        self.assertFalse(self.j.active())
        self.assertIn(saved["op"], fx.prs)
        self.assertEqual(fx.mutations["started"], 2)
        self.assertEqual(fx.mutations["done"], 2)

    def test_nested_work_checks_actual_service_headroom(self):
        budget = SandboxBudget()
        root = self.j.root
        for metric, limit in (("memory", 3 * 1024**3), ("pids", 512)):
            (root / (metric + ".max")).write_text(str(limit))
            (root / (metric + ".current")).write_text("0")
        self.assertTrue(budget.available(root))
        (root / "pids.current").write_text("500")
        self.assertFalse(budget.available(root))
        (root / "pids.current").write_text("10")
        (root / "memory.current").write_text(str(3 * 1024**3 - 1024))
        self.assertFalse(budget.available(root))
        (root / "memory.current").write_text("0")
        budget.active = 20
        self.assertFalse(budget.available(root))

    def test_shared_quota_and_release_after_exception(self):
        ready, release = Barrier(WIDTH + 1), Event()

        def request():
            with _reserve(lambda: WIDTH):
                ready.wait(timeout=10)
                release.wait(timeout=10)

        with ThreadPoolExecutor(max_workers=WIDTH) as workers:
            futures = [workers.submit(request) for _ in range(WIDTH)]
            try:
                ready.wait(timeout=10)
                self.assertTrue(_ACCOUNT.locked())
                with self.assertRaises(CapacityError), _reserve(lambda: 1000):
                    self.fail("over global ceiling")
            finally:
                release.set()
            for future in futures:
                future.result()
        with self.assertRaises(CapacityError), _reserve(lambda: 1), _reserve(lambda: 1):
            self.fail("over account allowance")
        self.assertFalse(_ACCOUNT.locked())
