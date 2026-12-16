from dataclasses import asdict
import os
import socket
import struct
from subprocess import TimeoutExpired
from time import monotonic_ns
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_foo_accounting_owner import (
    COVERAGE, INGEST, FooAccountingOwner, _startup_sha256, bind_accounting_identity_batch,
)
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

    def _manager_output(self, identities):
        return '\n\n'.join(
            f'Id={unit}\nActiveState=active\nMainPID={identity.pid}\nInvocationID={identity.invocation}'
            for unit, identity in zip(self.units, identities)) + '\n'

    def _packet(self, native, started):
        return dict(schema=INGEST, subject='native', selected=asdict(native), sequence=1,
                    coverage=list(COVERAGE), coverage_start_ns=started, from_ns=started,
                    through_ns=monotonic_ns(),
                    startup_sha256=_startup_sha256('native', native, started),
                    lost_events=0, model_calls=0, live_effects=0,
                    pending_model_calls=0, pending_live_effects=0)

    def _service(self, observe, identities):
        return FooAccountingOwner(owner=lambda: identities[0], native=lambda: identities[1],
            probe=lambda: identities[2], feed=lambda: identities[3], probe_uid=91, feed_uid=92,
            check_enrollment=lambda: None, observe_identities=observe)

    def _connection(self, peer):
        class Connection:
            family, type = socket.AF_UNIX, socket.SOCK_STREAM
            sent = []
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def settimeout(self, _): pass
            def getsockopt(self, *_): return struct.pack('iII', *peer, 0)
            def sendall(self, value): self.sent.append(value)
        return Connection()

    def test_transient_manager_timeout_refreshes_same_canonical_ingest_packet(self):
        identities = (ControlProcessIdentity(os.getpid(), 'a'*32),
                      ControlProcessIdentity(101, 'b'*32),
                      ControlProcessIdentity(102, 'c'*32),
                      ControlProcessIdentity(103, 'd'*32))
        observe = bind_accounting_identity_batch(self.units)
        service = self._service(observe, identities)
        packet = self._packet(identities[1], monotonic_ns())
        connection = self._connection((identities[3].pid, 92))

        class Stopped:
            calls = 0
            def is_set(self): return False
            def wait(self, _): self.calls += 1
        stopped = Stopped()
        with patch('uif.stokowski_foo_accounting_owner.subprocess.check_output',
                   side_effect=[TimeoutExpired('systemctl', 1), self._manager_output(identities),
                                self._manager_output(identities)]) as manager, \
             patch('uif.stokowski_foo_accounting_owner._read_deadline', return_value=wire(packet)), \
             self.assertLogs('uif.stokowski_foo_accounting_owner', 'WARNING') as logs:
            service.serve_connection(connection, ingest=True, stopped=stopped)
        self.assertEqual(manager.call_count, 3)
        self.assertEqual(stopped.calls, 1)
        self.assertEqual(decode(connection.sent[0]),
                         {'schema': INGEST, 'request_sha256': digest(packet)})
        self.assertEqual(service.pending_rows['native']['sequence'], 1)
        self.assertIn(digest(packet), logs.output[0])
        self.assertIn('timeout', logs.output[0])

    def test_unrecoverable_manager_observation_returns_typed_refusal_without_ingest(self):
        identities = (ControlProcessIdentity(os.getpid(), 'a'*32),
                      ControlProcessIdentity(101, 'b'*32),
                      ControlProcessIdentity(102, 'c'*32),
                      ControlProcessIdentity(103, 'd'*32))
        observe = bind_accounting_identity_batch(self.units)
        service = self._service(observe, identities)
        packet = self._packet(identities[1], monotonic_ns())
        connection = self._connection((identities[3].pid, 92))

        class Stopped:
            def is_set(self): return True
            def wait(self, _): self.fail('unrecoverable observation must not wait')
        stopped = Stopped()
        with patch('uif.stokowski_foo_accounting_owner.subprocess.check_output',
                   side_effect=TimeoutExpired('systemctl', 1)), \
             patch('uif.stokowski_foo_accounting_owner._read_deadline', return_value=wire(packet)):
            service.serve_connection(connection, ingest=True, stopped=stopped)
        self.assertEqual(decode(connection.sent[0]),
                         {'schema': INGEST, 'request_sha256': digest(packet),
                          'refused': 'accounting_manager_observation_unavailable'})
        self.assertEqual(service.pending_rows, {})

    def test_permanent_manager_read_does_not_retry(self):
        identities = (ControlProcessIdentity(os.getpid(), 'a'*32),
                      ControlProcessIdentity(101, 'b'*32),
                      ControlProcessIdentity(102, 'c'*32),
                      ControlProcessIdentity(103, 'd'*32))
        service = self._service(bind_accounting_identity_batch(self.units), identities)
        packet = self._packet(identities[1], monotonic_ns())
        connection = self._connection((identities[3].pid, 92))

        class Stopped:
            def is_set(self): return False
            def wait(self, _): self.fail('permanent manager failures are not refreshable')
        with patch('uif.stokowski_foo_accounting_owner.subprocess.check_output',
                   side_effect=UnicodeError('not logged')), \
             patch('uif.stokowski_foo_accounting_owner._read_deadline', return_value=wire(packet)) as read, \
             self.assertLogs('uif.stokowski_foo_accounting_owner', 'WARNING') as logs:
            service.serve_connection(connection, ingest=True, stopped=Stopped())
        read.assert_called_once()
        self.assertIn('unicode_error', logs.output[0])
        self.assertIn(digest(packet), logs.output[0])
        self.assertNotIn('not logged', logs.output[0])
        self.assertEqual(decode(connection.sent[0])['refused'],
                         'accounting_manager_observation_unavailable')
        self.assertEqual(service.pending_rows, {})

    def test_stop_after_final_identity_refresh_refuses_without_mutating_rows(self):
        identities = (ControlProcessIdentity(os.getpid(), 'a'*32),
                      ControlProcessIdentity(101, 'b'*32),
                      ControlProcessIdentity(102, 'c'*32),
                      ControlProcessIdentity(103, 'd'*32))
        service = self._service(bind_accounting_identity_batch(self.units), identities)
        packet = self._packet(identities[1], monotonic_ns())
        connection = self._connection((identities[3].pid, 92))

        class Stopped:
            stopped = False
            def is_set(self): return self.stopped
            def wait(self, _): self.stopped = True
        stopped = Stopped()
        with patch('uif.stokowski_foo_accounting_owner.subprocess.check_output',
                   side_effect=[self._manager_output(identities), TimeoutExpired('systemctl', 1)]), \
             patch('uif.stokowski_foo_accounting_owner._read_deadline', return_value=wire(packet)):
            service.serve_connection(connection, ingest=True, stopped=stopped)
        self.assertTrue(stopped.stopped)
        self.assertEqual(decode(connection.sent[0])['refused'],
                         'accounting_manager_observation_unavailable')
        self.assertEqual(service.pending_rows, {})
        self.assertIsNone(service.pending_generation)
