import unittest
from types import SimpleNamespace

from uif.handoff_store import Hold
from uif.stokowski_foo_held_checkpoint import capture_foo_held_failed_checkpoint, bind_foo_held_failed_verifier

try:
    from stokowski.models import RunAttempt
    from stokowski.pool import ConcurrencyPool
except ModuleNotFoundError:
    RunAttempt = ConcurrencyPool = None


@unittest.skipUnless(RunAttempt is not None, "requires pinned Native Core")
class HeldCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.issue = "4d77dd5b-3953-471f-aecc-a0ba78deeef1"
        self.pins = {key: char * 64 for key, char in zip(("claim_sha256", "fence_sha256", "journal_sha256", "replay_fence_sha256", "owner_sha256", "workspace_sha256", "original_sha256"), "1234567")}
        failed = RunAttempt(issue_id=self.issue, issue_identifier="UIF-1", attempt=None,
                            state_name="investigate", status="failed", session_id=None, error="unknown")
        settling = [RunAttempt(issue_id=f"00000000-0000-4000-8000-{number:012d}",
                     issue_identifier=f"UIF-{number + 20}", status="settling") for number in range(1, 8)]
        self.owner = SimpleNamespace(project_name="UIF", _running=True,
            running={self.issue: failed, **{item.issue_id: item for item in settling}},
            claimed={self.issue}, _slot_held={self.issue}, _tasks={}, _retry_timers={},
            pool=ConcurrencyPool(global_cap=8, per_project_caps={"UIF": 8, "Other": 1},
                running_per_project={"UIF": 1}, paused={"UIF", "Other"}))
        self.excluded = True

    def capture(self):
        return capture_foo_held_failed_checkpoint(self.owner, project="UIF", issue_id=self.issue,
            issue_identifier="UIF-1", read_custody=lambda: dict(self.pins), verify_exclusion=lambda: self.excluded)

    def test_exact_failed_row_keeps_settling_originals_visible(self):
        checkpoint = self.capture()
        self.assertIsNone(checkpoint.row["attempt"])
        self.assertEqual(checkpoint.row["error"], "unknown")
        self.assertEqual(len(self.owner.running), 8)
        verify = bind_foo_held_failed_verifier(checkpoint, read_custody=lambda: dict(self.pins), verify_exclusion=lambda: self.excluded)
        self.assertTrue(verify(dict(checkpoint.row)))

    def test_finished_core_task_is_observed_in_place_only_on_its_owner_loop(self):
        import asyncio

        async def check():
            task = asyncio.create_task(asyncio.sleep(0))
            self.owner._tasks[self.issue] = task
            with self.assertRaises(Hold):
                self.capture()
            await task
            self.assertIsNone(self.capture().row['attempt'])
            self.assertIs(self.owner._tasks[self.issue], task)

        asyncio.run(check())

        async def other_loop():
            with self.assertRaises(Hold):
                self.capture()

        asyncio.run(other_loop())

        async def canceled():
            task = asyncio.create_task(asyncio.sleep(0))
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            self.owner._tasks[self.issue] = task
            with self.assertRaises(Hold):
                self.capture()

        asyncio.run(canceled())

    def test_tasks_slot_claim_and_custody_drift_refuse(self):
        for mutate in (lambda: self.owner._tasks.update({self.issue: SimpleNamespace(done=lambda: False)}),
                       lambda: self.owner._slot_held.remove(self.issue),
                       lambda: self.owner.claimed.remove(self.issue)):
            mutate()
            with self.assertRaises(Hold): self.capture()
            self.setUp()
        checkpoint = self.capture()
        self.pins["journal_sha256"] = "0" * 64
        with self.assertRaises(Hold): bind_foo_held_failed_verifier(checkpoint, read_custody=lambda: dict(self.pins), verify_exclusion=lambda: True)(checkpoint.row)

    def test_unpaused_lane_timer_active_status_or_mid_read_drift_refuse(self):
        self.owner.pool.paused.remove("Other")
        with self.assertRaises(Hold): self.capture()
        self.setUp(); self.owner._retry_timers["timer"] = object()
        with self.assertRaises(Hold): self.capture()
        self.setUp(); next(item for key, item in self.owner.running.items() if key != self.issue).status = "running"
        with self.assertRaises(Hold): self.capture()
        self.setUp()
        def drift():
            self.owner.running[self.issue].error = "changed during custody read"
            return dict(self.pins)
        with self.assertRaises(Hold): capture_foo_held_failed_checkpoint(self.owner, project="UIF", issue_id=self.issue,
            issue_identifier="UIF-1", read_custody=drift, verify_exclusion=lambda: True)

    def test_verifier_uses_strict_type_equality(self):
        self.owner.running[self.issue].attempt = 1
        checkpoint = self.capture()
        verify = bind_foo_held_failed_verifier(checkpoint, read_custody=lambda: dict(self.pins),
                                                verify_exclusion=lambda: True)
        with self.assertRaises(Hold): verify(dict(checkpoint.row, attempt=True))
