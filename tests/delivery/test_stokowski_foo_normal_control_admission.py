from contextlib import contextmanager
import socket
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

from uif.handoff_store import Hold
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_owner_transport import (
    AssessAdmissionHint, _ACK, _ADMISSION, _ASSESS_ADMISSION, _admission_batch, _packet,
)
from uif.stokowski_foo_normal_control_admission import mount_foo_normal_control_admission
from uif.stokowski_foo_normal_owner_package import FooControlIntakePorts
import test_ordinary_control_launch as fixtures

MODULE = "uif.stokowski_foo_normal_control_admission"


class FooNormalControlAdmissionTest(TestCase):
    def setUp(self):
        f = fixtures.ControlLaunchTest()
        f.setUp()
        self.binding = f.binding
        self.release = f.binding.release_binding_sha256
        self.control = FooControlIntakePorts(*(Mock() for _ in range(5)))
        self.notify = Mock()
        self.hint, self.other, self.peer = (
            OrdinaryAdmissionCandidate(project, str(uuid4()), "b"*64)
            for project in ("UIF", "UIF", "OffMenu")
        )
        self.forwarded = []

        def previous(connection):
            self.forwarded.append(connection.recv(8192))
            connection.sendall(_ACK)
        self.mounted = mount_foo_normal_control_admission(binding=self.binding, control=self.control,
                                                         notify_publisher=self.notify)
        self.receive = self.mounted.normal_admission_mount(previous)

    def deliver(self, wire):
        one, two = socket.socketpair()
        with one, two, patch(MODULE + ".os", NS(geteuid=lambda: 983)), patch(MODULE + "._peer_equals") as check:
            one.sendall(wire)
            one.shutdown(socket.SHUT_WR)
            self.receive(two)
            check.assert_called_once_with(two, 1000)
            return one.recv(8192)

    def deliver_offline(self, wire):
        connection = MagicMock(family=socket.AF_UNIX, type=socket.SOCK_STREAM)
        with (patch(MODULE + '.os', NS(geteuid=lambda: 983)),
              patch(MODULE + '._peer_equals') as check,
              patch(MODULE + '._read_deadline', return_value=wire)):
            self.receive(connection)
            check.assert_called_once_with(connection, 1000)
        connection.sendall.assert_called_once_with(_ACK)

    def test_normal_single_uses_prepared_original_and_only_notifies_publisher(self):
        self.assertEqual(self.deliver(_packet(_ADMISSION, self.release, self.hint)), _ACK)
        self.control.prepare.assert_called_once_with(self.hint)
        self.notify.assert_called_once_with(self.hint)
        self.control.advance.assert_not_called()
        self.assertEqual(self.forwarded, [])

    def test_mixed_batch_keeps_ordinary_peer_and_does_not_notify_for_held_issue(self):
        self.control.prepare_batch.return_value = (None, object())
        hints = (self.hint, self.other, self.peer)
        self.assertEqual(self.deliver(_admission_batch(self.release, hints)), _ACK)
        self.control.prepare_batch.assert_called_once_with((self.hint, self.other))
        self.notify.assert_called_once_with(self.other)
        self.assertEqual(self.forwarded, [_admission_batch(self.release, (self.peer,))])

    def test_unconfirmed_notify_and_wrong_release_are_not_admission(self):
        self.notify.side_effect = OSError("publication unknown")
        with self.assertRaises(OSError):
            self.deliver(_packet(_ADMISSION, self.release, self.hint))
        with self.assertRaises(Hold):
            self.deliver(_packet(_ADMISSION, "c"*64, self.hint))
        self.control.prepare.assert_called_once_with(self.hint)

    def test_fence_covers_prepare_through_publisher_notification(self):
        observed = []

        @contextmanager
        def shared():
            observed.append('enter')
            try:
                yield
            finally:
                observed.append('exit')

        self.control.prepare.side_effect = lambda _: observed.append('prepare')
        self.notify.side_effect = lambda _: observed.append('notify')
        with patch(MODULE + '.shared_retirement_fence', shared):
            self.deliver_offline(_packet(_ADMISSION, self.release, self.hint))
        self.assertEqual(observed, ['enter', 'prepare', 'notify', 'exit'])

    def test_exclusive_retirement_holds_uif_admission_and_preserves_peer_batch(self):
        with patch(MODULE + '.shared_retirement_fence', side_effect=Hold('foo_retirement_fence_busy')):
            with self.assertRaisesRegex(Hold, 'fence_busy'):
                self.deliver_offline(_packet(_ADMISSION, self.release, self.hint))
            with self.assertRaisesRegex(Hold, 'fence_busy'):
                self.deliver_offline(_admission_batch(self.release, (self.hint,)))
            assess = AssessAdmissionHint(self.hint.issue_id, self.hint.scope_sha256, 'assess-attempt')
            with self.assertRaisesRegex(Hold, 'fence_busy'):
                self.deliver_offline(_packet(_ASSESS_ADMISSION, self.release, assess))
            self.deliver_offline(_admission_batch(self.release, (self.hint, self.peer)))
        self.assertEqual(self.forwarded, [_admission_batch(self.release, (self.peer,))])
        self.control.prepare.assert_not_called()
        self.control.prepare_batch.assert_not_called()
        self.notify.assert_not_called()
