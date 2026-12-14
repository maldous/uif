"""Synthetic installer-trigger IPC, using the real protected publisher recovery."""
from contextlib import contextmanager
from contextlib import redirect_stderr
from dataclasses import asdict, replace
from io import StringIO
from pathlib import Path
import socket
import unittest
from unittest.mock import Mock, patch

import test_stokowski_foo_independent_probe_service as service_tests
import test_stokowski_foo_independent_probe_owner as owner_tests

MODULE = service_tests.MODULE
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_independent_probe_service import (
    bind_foo_probe_service, bind_foo_probe_publish_client,
)

SCHEMA = 'uif.foo-independent-probe-publish/1'
HELD_READ = 'uif.foo-held-probe-read/1'


class ProbeTrigger(unittest.TestCase):
    args = service_tests.ProbeOwnerServiceTests.args

    def setUp(self):
        service_tests.ProbeOwnerServiceTests.setUp(self)
        self.enrollment = dict(schema='uif.foo-probe-trigger-enrollment/1',
            installer_unit='installer.service', installer_uid=0,
            owner_unit=self.profile['owner_unit'], socket=self.profile['socket'],
            probe_enrollment_sha256=self.profile['probe_enrollment_sha256'])
        self.profile.update(trigger_enrollment_path='/fixture/trigger.json',
                            trigger_enrollment_sha256=digest(self.enrollment))
        self.reader.side_effect = lambda path: (self.enrollment if path == Path('/fixture/trigger.json')
                                               else self.profile)
        self.installer = Mock(return_value=ControlProcessIdentity(202, 'c'*32))
        self.bootstrap_reader = Mock(return_value=ControlProcessIdentity(303, 'd'*32))
        self.enterContext(patch(MODULE+'bind_control_systemd_identity', side_effect={
            'probe.service': self.owner, 'verifier.service': self.peer,
            'installer.service': self.installer,
            'bootstrap-reader.service': self.bootstrap_reader}.__getitem__))
        self.connection = Mock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)

    # Base checks exercise the legacy profile separately in its own test module.
    def test_check_mode_is_no_bind_no_reads_beyond_profile(self):
        with patch(MODULE+'socket.socket', side_effect=AssertionError):
            bind_foo_probe_service(**self.args(), check_only=True)
        self.owner.assert_not_called()
        self.installer.assert_not_called()

    def real_service(self):
        fixture = owner_tests.ProbeOwner()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.owner.return_value = fixture.control_identity.return_value
        self.profile['probe_enrollment_sha256'] = '9'*64
        self.enrollment['probe_enrollment_sha256'] = '9'*64
        self.profile['trigger_enrollment_sha256'] = digest(self.enrollment)
        for field, value in [('input_root', fixture.input), ('journal_root', fixture.journal),
                             ('receipt_root', fixture.receipt), ('health_root', fixture.health)]:
            self.profile[field] = str(value)
        @contextmanager
        def directory(path, uid):
            self.assertEqual(uid, 0)
            yield path
        self.enterContext(patch(MODULE+'_protected_directory', side_effect=directory))
        self.enterContext(patch(MODULE+'_read_record_at', side_effect=lambda root, name, uid:
            (root/name).read_bytes() if (root/name).exists() else None))
        self.enterContext(patch(MODULE+'bind_protected_probe_original_reader',
                               return_value=lambda loc: fixture.f.proof))
        self.enterContext(patch(MODULE+'bind_foo_protected_probe_owner', return_value=fixture.publish))
        self.peer_check = self.enterContext(patch(MODULE+'_peer_equals'))
        service = bind_foo_probe_service(**self.args())
        request = wire(dict(schema=SCHEMA, **asdict(fixture.loc)))
        return fixture, service, request

    def test_publish_success_returns_only_observed_proof_hashes(self):
        f, service, request = self.real_service()
        reply = decode(service.dispatch(self.connection, request))
        retained = decode(next(f.receipt.iterdir()).read_bytes())
        health = decode(next(f.health.iterdir()).read_bytes())
        self.assertEqual(reply, dict(schema=SCHEMA, request_sha256=digest(decode(request)),
            owner_invocation=self.owner.return_value.invocation,
            probe_sha256=digest(retained), health_sha256=digest(health)))
        self.peer_check.assert_called_with(self.connection, 0, 202)
        self.assertEqual(f.health_check.call_count, 1)

    def test_uncertain_publication_reconciles_pending_without_reprobe(self):
        f, service, request = self.real_service()
        f.abort_final = True
        with self.assertRaises(OSError):
            service.dispatch(self.connection, request)
        self.assertEqual(f.health_check.call_count, 1)
        self.assertTrue(list(f.journal.iterdir()))
        f.abort_final = False
        first = service.dispatch(self.connection, request)
        self.assertEqual(service.dispatch(self.connection, request), first)
        self.assertEqual(f.health_check.call_count, 1)
        self.assertEqual(f.events, ['journal', 'journal', 'health', 'out'])

    def test_lookup_owner_cannot_trigger_and_caller_proof_is_rejected(self):
        f, service, request = self.real_service()
        with patch(MODULE+'_peer_equals', side_effect=Hold('wrong_peer')):
            with self.assertRaisesRegex(Hold, 'wrong_peer'):
                service.dispatch(self.connection, request)
        with self.assertRaisesRegex(Hold, 'service_request'):
            service.dispatch(self.connection, wire(dict(decode(request), proof={})))
        f.health_check.assert_not_called()

    def test_enrollment_must_pin_distinct_uid_zero_installer(self):
        for key, bad in [('installer_uid', 101), ('installer_unit', 'verifier.service'),
                         ('owner_unit', 'other.service'), ('socket', '/other/socket')]:
            with self.subTest(key=key):
                original = self.enrollment[key]
                self.enrollment[key] = bad
                self.profile['trigger_enrollment_sha256'] = digest(self.enrollment)
                with self.assertRaisesRegex(Hold, 'trigger_enrollment'):
                    bind_foo_probe_service(**self.args(), check_only=True)
                self.enrollment[key] = original
        self.profile['trigger_enrollment_sha256'] = 'f'*64
        with self.assertRaisesRegex(Hold, 'trigger_enrollment'):
            bind_foo_probe_service(**self.args(), check_only=True)

    def test_client_authenticates_both_roles_and_never_retries_lost_reply(self):
        f, service, request = self.real_service()
        reply = service.dispatch(self.connection, request)
        client = bind_foo_probe_publish_client(profile_path=self.args()['profile_path'],
                                               profile_sha256=digest(self.profile))
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        with patch(MODULE+'os.getpid', return_value=202), \
             patch(MODULE+'socket.socket', return_value=connection) as connect, \
             patch(MODULE+'_socket_custody'), \
             patch(MODULE+'_read_deadline', return_value=reply) as read:
            self.assertEqual(client(f.loc), {key: decode(reply)[key]
                for key in ('probe_sha256', 'health_sha256')})
            self.peer_check.assert_called_with(connection, 0, self.owner.return_value.pid)
            read.side_effect = TimeoutError('lost reply')
            before = connect.call_count
            with self.assertRaises(TimeoutError):
                client(f.loc)
            self.assertEqual(connect.call_count, before+1)
            with patch(MODULE+'_peer_equals', side_effect=Hold('wrong_probe')):
                with self.assertRaisesRegex(Hold, 'wrong_probe'):
                    client(f.loc)
            with patch(MODULE+'os.getpid', return_value=101):
                with self.assertRaisesRegex(Hold, 'trigger_owner'):
                    client(f.loc)

    def test_interruption_before_pending_does_not_remeasure(self):
        f, service, request = self.real_service()
        self.assertTrue(service.process_listener)
        f.health_check.side_effect = TimeoutError("measurement interrupted")
        with self.assertRaises(TimeoutError):
            service.dispatch(self.connection, request)
        with self.assertRaisesRegex(Hold, "measurement_uncertain"):
            service.dispatch(self.connection, request)
        self.assertEqual(f.health_check.call_count, 1)
        self.assertEqual(f.events, ["journal"])

    def test_held_read_requires_installer_authentication_and_enabled_callback(self):
        f, service, _ = self.real_service()
        request = wire({'schema': HELD_READ, 'nonce': 'x'})
        with self.assertRaisesRegex(Hold, 'held_read_enrollment'):
            service.dispatch(self.connection, request)
        with patch(MODULE+'_peer_equals', side_effect=Hold('wrong_installer')):
            with self.assertRaisesRegex(Hold, 'wrong_installer'):
                service.dispatch(self.connection, request)
        f.health_check.assert_not_called()

    def test_held_read_returns_trusted_bytes_and_refuses_enrollment_drift(self):
        request = wire({'schema': HELD_READ, 'nonce': 'x'})
        drifted = False
        def held(connection, raw):
            if drifted:
                self.profile['trigger_enrollment_sha256'] = 'f'*64
            return b'held-read-receipt'
        self.callbacks = replace(self.callbacks, held_read=held, held_reader_unit='installer.service')
        _, service, _ = self.real_service()
        self.assertEqual(service.dispatch(self.connection, request), b'held-read-receipt')
        drifted = True
        with self.assertRaisesRegex(Hold, 'trigger_enrollment'):
            service.dispatch(self.connection, request)

    def test_held_read_uses_enrolled_bootstrap_reader_not_delivery_installer(self):
        request = wire({'schema': HELD_READ, 'nonce': 'x'})
        held = Mock(return_value=b'held-read-receipt')
        self.callbacks = replace(self.callbacks, held_read=held,
                                 held_reader_unit='bootstrap-reader.service')
        _, service, _ = self.real_service()
        self.assertEqual(service.dispatch(self.connection, request), b'held-read-receipt')
        self.peer_check.assert_called_with(self.connection, 0, 303)
        self.assertGreaterEqual(self.bootstrap_reader.call_count, 2)
        self.installer.assert_not_called()

    def test_held_read_logs_only_bounded_refusal_when_reader_identity_drifts(self):
        request = wire({'schema': HELD_READ, 'nonce': 'x'})
        self.callbacks = replace(self.callbacks, held_read=lambda *_: b'held-read-receipt',
                                 held_reader_unit='bootstrap-reader.service')
        _, service, _ = self.real_service()
        self.bootstrap_reader.side_effect = [ControlProcessIdentity(303, 'd'*32),
                                             ControlProcessIdentity(304, 'e'*32)]
        stderr = StringIO()
        with redirect_stderr(stderr), self.assertRaisesRegex(Hold, 'held_read_changed'):
            service.dispatch(self.connection, request)
        self.assertEqual(stderr.getvalue(),
                         'foo_probe_held_read_refused type=Hold code=foo_probe_held_read_changed\n')

    def test_held_read_requires_an_explicit_reader_enrollment(self):
        self.callbacks = replace(self.callbacks, held_read=lambda *_: b'held-read-receipt')
        with self.assertRaisesRegex(Hold, 'service_callbacks'):
            bind_foo_probe_service(**self.args())


class ListenerRestart(unittest.TestCase):
    """Use actual Linux socket files, accept, credentials and cleanup.

    Only the protected directory and role owner are mapped into the test UID.
    """
    def setUp(self):
        import os
        from tempfile import TemporaryDirectory
        from uif import stokowski_foo_process_listener as listener
        run = Path(self.enterContext(TemporaryDirectory())).resolve()
        parent = run / 'probe'
        parent.mkdir()
        parent.chmod(0o710)
        self.path = parent / 'owner.sock'
        self.endpoint = listener.OwnerEndpoint(self.path, 0)
        self.gid = os.getegid() or 1234
        self.enterContext(patch.object(listener, '_RUN', run))
        self.enterContext(patch.dict(os.environ, LISTEN_FDS=''))
        self.enterContext(patch.object(os, 'getresuid', return_value=(0, 0, 0)))
        self.enterContext(patch.object(os, 'getegid', return_value=self.gid))
        real_fstat, real_stat = os.fstat, os.stat
        def role(item):
            fields = list(item)
            fields[4:6] = 0, self.gid
            return os.stat_result(fields)
        self.enterContext(patch.object(os, 'fstat', side_effect=lambda fd: role(real_fstat(fd))))
        self.enterContext(patch.object(os, 'stat', side_effect=lambda *a, **kw: role(real_stat(*a, **kw))))
        self.listen = lambda: listener.owner_listener(self.endpoint, self.gid)

    def test_start_and_restart_at_same_path_under_restrictive_umask(self):
        import os
        import stat
        from uif.stokowski_cloudflare.ordinary_owner_transport import _peer_equals
        for _ in range(2):
            previous = os.umask(0o077)
            try:
                with self.listen() as listener, socket.socket(socket.AF_UNIX) as client:
                    self.assertEqual(stat.S_IMODE(self.path.lstat().st_mode), 0o660)
                    client.connect(str(self.path))
                    with listener.accept()[0] as received:
                        for connection in (received, client):
                            _peer_equals(connection, os.getuid(), os.getpid())
            finally:
                os.umask(previous)
            self.assertFalse(self.path.exists())

    def test_existing_or_replaced_path_is_never_removed(self):
        with self.assertRaisesRegex(Hold, 'listener_replaced'):
            with self.listen():
                self.path.unlink()
                self.path.write_bytes(b'foreign')
        with self.assertRaises(OSError):
            with self.listen():
                self.fail('unexpected listener')
        self.assertEqual(self.path.read_bytes(), b'foreign')
