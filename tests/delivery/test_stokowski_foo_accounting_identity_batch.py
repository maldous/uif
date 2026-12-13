from subprocess import TimeoutExpired
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold
from uif.stokowski_foo_accounting_owner import bind_accounting_identity_batch
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity


class AccountingIdentityBatchTests(TestCase):
    units = ('accounting.service', 'native.service', 'probe.service', 'feed.service')

    def output(self, *, index=None, state='active'):
        index = tuple(reversed(range(4))) if index is None else index
        return '\n\n'.join(f'Id={self.units[i]}\nActiveState={state}\n'
                           f'MainPID={100+i}\nInvocationID={str(i+1)*32}' for i in index) + '\n'

    def test_one_bounded_read_maintains_role_order(self):
        observe = bind_accounting_identity_batch(self.units)
        with patch('uif.stokowski_foo_accounting_owner.subprocess.check_output',
                   return_value=self.output()) as call:
            self.assertEqual(observe(), tuple(ControlProcessIdentity(100+i, str(i+1)*32) for i in range(4)))
        call.assert_called_once()
        self.assertEqual(call.call_args.kwargs['timeout'], 1)
        self.assertEqual(tuple(call.call_args.args[0][2:6]), self.units)

    def test_missing_duplicate_stale_or_malformed_manager_rows_refused(self):
        observe = bind_accounting_identity_batch(self.units)
        invalid = (self.output(index=(0,1,2)), self.output(index=(0,1,2,2)),
                   self.output(state='failed'), self.output().replace('MainPID=100', 'MainPID=0'),
                   self.output().replace('native.service', 'other.service'))
        for value in invalid:
            with self.subTest(value=value), patch('uif.stokowski_foo_accounting_owner.subprocess.check_output',
                       return_value=value), self.assertRaises(Hold):
                observe()

    def test_manager_timeout_is_bounded_refusal(self):
        observe = bind_accounting_identity_batch(self.units)
        with patch('uif.stokowski_foo_accounting_owner.subprocess.check_output',
                   side_effect=TimeoutExpired('systemctl', 1)), self.assertRaisesRegex(
                       Hold, 'accounting_manager_observation_unavailable'):
            observe()
