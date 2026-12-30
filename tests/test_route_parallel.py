"""Repository isolation at the merge submission boundary."""

import unittest
from threading import Barrier, Event
from unittest.mock import patch

import test_routes

from uif.parallel import DeliveryPool
from uif.publisher import ReviewEvidence

_TIMEOUT = 5


class ObservedLock:
    """Signal real contention on the scheduler's existing repository lock."""

    def __init__(self, lock):
        self.lock = lock
        self.contended = Event()

    def __enter__(self):
        if not self.lock.acquire(blocking=False):
            self.contended.set()
            if not self.lock.acquire(timeout=_TIMEOUT):
                raise AssertionError("repository lock did not become available")

    def __exit__(self, *exc):
        self.lock.release()


class RouteParallelTests(unittest.TestCase):
    setUp = test_routes.RouteTests.setUp
    close = test_routes.RouteTests.close
    boot = test_routes.RouteTests.boot
    add = test_routes.RouteTests.add
    op = test_routes.RouteTests.op

    def prepare(self, *routes):
        self.boot()
        pool = DeliveryPool(self.engine)
        self.addCleanup(pool.close)
        issues = [self.add(route) for route in routes]
        pool.tick()
        for future in pool.pending.values():
            future.result(timeout=_TIMEOUT)
        originals = [self.op(issue) for issue in issues]
        self.assertEqual([op["stage"] for op in originals], ["review"] * len(issues))
        return pool, originals

    def hook_merge_transport(self, publisher, on_transport):
        original = publisher.merge_pr

        def merge(
            target, number, review, *, before_submit, on_verified, before_transport
        ):
            def transport():
                before_transport()
                on_transport(target)

            return original(
                target,
                number,
                review,
                before_submit=before_submit,
                on_verified=on_verified,
                before_transport=transport,
            )

        self.enterContext(patch.object(publisher, "merge_pr", new=merge))

    def assert_original_merge(self, original, publisher):
        current = self.op(original["id"])
        self.assertEqual(current["stage"], "done")
        self.assertEqual(current["op"], original["op"])
        self.assertEqual(current["target"], original["target"])
        target, number, review = next(
            row
            for row in publisher.merge_targets
            if row[0].operation_id == original["op"]
        )
        self.assertEqual(target.repository, original["target"]["repository"])
        self.assertEqual(target.candidate_tree, original["target"]["candidate_tree"])
        self.assertEqual(number, current["pr"])
        self.assertEqual(
            review,
            ReviewEvidence(
                original["target"]["candidate_sha"],
                original["target"]["base_sha"],
                original["reviewer"],
                (),
            ),
        )

    def test_unrelated_repositories_overlap_at_merge_submission(self):
        pool, originals = self.prepare(1, 2)
        rendezvous = Barrier(2)
        publishers = self.publishers[1:3]
        for publisher in publishers:
            self.hook_merge_transport(
                publisher, lambda target: rendezvous.wait(timeout=_TIMEOUT)
            )

        try:
            pool.tick()
            for op in originals:
                pool.pending[op["op"]].result(timeout=_TIMEOUT * 2)
        finally:
            rendezvous.abort()

        for op, publisher in zip(originals, publishers, strict=True):
            self.assertEqual(publisher.mutations["merge"], 1)
            self.assert_original_merge(op, publisher)

    def test_same_repository_waits_at_merge_while_unrelated_repository_finishes(self):
        pool, (first, second, unrelated) = self.prepare(1, 1, 2)
        shared, independent = self.publishers[1:3]
        repository = first["repository_id"]
        lock = ObservedLock(self.engine.route_locks[repository])
        self.enterContext(patch.dict(self.engine.route_locks, {repository: lock}))
        first_submitting = Event()
        release_first = Event()
        second_submitting = Event()
        preflight = shared.preflight

        def ordered_preflight(target, number, review):
            if target.operation_id == second["op"]:
                self.assertTrue(
                    first_submitting.wait(_TIMEOUT),
                    "first merge did not enter transport",
                )
            return preflight(target, number, review)

        def transport(target):
            if target.operation_id == first["op"]:
                first_submitting.set()
                self.assertTrue(
                    release_first.wait(_TIMEOUT), "first merge was not released"
                )
            else:
                second_submitting.set()

        self.enterContext(patch.object(shared, "preflight", new=ordered_preflight))
        self.hook_merge_transport(shared, transport)
        try:
            pool.tick()
            self.assertTrue(
                lock.contended.wait(_TIMEOUT),
                "second merge did not encounter contention",
            )
            pool.pending[unrelated["op"]].result(timeout=_TIMEOUT)
            self.assert_original_merge(unrelated, independent)
            self.assertFalse(second_submitting.is_set())
            self.assertEqual(shared.mutations["merge"], 0)
            self.assertIn(
                "submission_boundary", self.op(first["id"])["effects"]["merge"]
            )
            self.assertNotIn("merge", self.op(second["id"])["effects"])
        finally:
            release_first.set()

        for op in (first, second):
            pool.pending[op["op"]].result(timeout=_TIMEOUT)
            self.assert_original_merge(op, shared)
        self.assertEqual(
            [target.operation_id for target, _, _ in shared.merge_targets],
            [first["op"], second["op"]],
        )
