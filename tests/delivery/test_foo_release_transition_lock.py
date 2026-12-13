"""A real same-host lock is shared by release and maintenance."""
import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import IsolatedAsyncioTestCase, TestCase, skipUnless

from uif.handoff_store import Hold
from uif.stokowski_foo_release_events import finish_release_worker, release_transition_lock


@skipUnless(os.geteuid() > 0, "exercise the unprivileged Native owner")
class ReleaseTransitionLockTests(TestCase):
    def test_release_and_maintenance_exclude_each_other_without_replacing_directory(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        uid = os.geteuid()
        before = root.stat()
        with release_transition_lock(root, uid, exclusive=True):
            with self.assertRaisesRegex(Hold, "foo_release_transition_busy"):
                with release_transition_lock(root, uid, exclusive=False):
                    self.fail("release entered during maintenance")
        with release_transition_lock(root, uid, exclusive=False):
            with self.assertRaisesRegex(Hold, "foo_release_transition_busy"):
                with release_transition_lock(root, uid, exclusive=True):
                    self.fail("maintenance entered during release")
        self.assertTrue(os.path.samestat(before, root.stat()))
        self.assertEqual(list(root.iterdir()), [])



@skipUnless(os.geteuid() > 0, "exercise the unprivileged Native owner")
class FencedCancellationTests(IsolatedAsyncioTestCase):
    async def test_cancelled_release_keeps_lock_until_started_thread_finishes(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        entered, finish = Event(), Event()

        def bounded_release():
            entered.set()
            if not finish.wait(3):
                raise TimeoutError("fixture failed to finish")

        async def native():
            with release_transition_lock(root, os.geteuid(), exclusive=False):
                await finish_release_worker(bounded_release)

        task = asyncio.create_task(native())
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 2))
            # Model event-loop shutdown: cancel all tasks other than the
            # test driver, not just the task that owns the fence.
            for pending in asyncio.all_tasks() - {asyncio.current_task()}:
                pending.cancel()
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            with self.assertRaisesRegex(Hold, "foo_release_transition_busy"):
                with release_transition_lock(root, os.geteuid(), exclusive=True):
                    self.fail("maintenance entered while a cancelled release was still outstanding")
        finally:
            finish.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        with release_transition_lock(root, os.geteuid(), exclusive=True):
            pass
