import unittest

from rehearse_foo_combined_rollback import Member, rehearse, rollback_order


class CombinedRollbackRehearsal(unittest.TestCase):
    def setUp(self):
        self.members = (
            Member('/shared/config', None, '1' * 64),
            Member('/control/entry', '2' * 64, '3' * 64),
            Member('/publisher/socket', None, '4' * 64),
            Member('/native/selector', '5' * 64, '6' * 64),
            Member('/control/recovery', '7' * 64, '7' * 64),
        )

    def test_all_forward_and_reverse_interruptions(self):
        self.assertEqual(rehearse(self.members), 20)
        final = {m.path: m.after for m in self.members}
        self.assertEqual(rollback_order(self.members, final), self.members[3::-1])

    def test_no_rollback_over_foreign_or_changed_bytes(self):
        final = {m.path: m.after for m in self.members}
        for m in self.members:
            with self.subTest(path=m.path), self.assertRaisesRegex(ValueError, 'exact release prefix'):
                rollback_order(self.members, {**final, m.path: 'a' * 64})

    def test_cannot_treat_non_prefix_as_our_partial_install(self):
        final = {m.path: m.after for m in self.members}
        final['/control/entry'] = self.members[1].before
        with self.assertRaisesRegex(ValueError, 'exact release prefix'):
            rollback_order(self.members, final)

    def test_missing_or_duplicate_members_are_not_absence(self):
        before = {m.path: m.before for m in self.members}
        with self.assertRaisesRegex(ValueError, 'inventory differs'):
            rollback_order(self.members, {k: v for k, v in before.items() if k != '/publisher/socket'})
        with self.assertRaisesRegex(ValueError, 'inventory differs'):
            rollback_order((*self.members, self.members[0]), before)
