"""A real same-host lock is shared by release and maintenance."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from uif.handoff_store import Hold
from uif.stokowski_foo_release_events import release_transition_lock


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
