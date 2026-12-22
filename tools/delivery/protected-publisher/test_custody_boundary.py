import fcntl
import unittest
from unittest.mock import patch

import test_publish as fixture


class TestCustodyBoundary(unittest.TestCase):
    def setUp(self):
        fixture.TestPublication.setUp(self)
        self.epoch = 1

    def test_stale_owner_rechecked_before_merge_under_existing_lock(self):
        original_run = self.run_fake

        def run(*args, **kwargs):
            if args[0] == fixture.scope["READER"] and args[1] == "before":
                with open(fixture.ROOT / "publish-document", "rb") as peer:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(peer, fcntl.LOCK_EX | fcntl.LOCK_NB)
                # Model evidence that authority changed since the first check.
                # This is not a real durable election or a lease implementation.
                self.epoch = 2
            return original_run(*args, **kwargs)

        def fence():
            if self.epoch != 1:
                raise SystemExit("stale owner epoch")

        with patch.dict(fixture.scope, run=run), self.assertRaisesRegex(SystemExit, "stale owner epoch"):
            fixture.publish(*self.args, check_scope=fence)
        self.assertEqual(self.effects, ["push", "create"])


TestCustodyBoundary.run_fake = fixture.TestPublication.run_fake
TestCustodyBoundary.api_fake = fixture.TestPublication.api_fake
