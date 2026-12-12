import os
import socket
import unittest
from unittest.mock import Mock, patch

from test_stokowski_normal_terminal_completion import Fixture
from uif.handoff_store import Hold, decode
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_normal_git_custody_evidence import _request, bind_native_custody_evidence


class CustodyEvidence(unittest.TestCase):
    def setUp(self):
        fixture = Fixture()
        fixture.setup(self)
        self.proof = fixture.proof
        self.uid = os.geteuid() or 1000
        self.process = ControlProcessIdentity(42, 'a' * 32)
        self.operation = 'b' * 32
        self.release = 'c' * 64
        self.selected = Mock(return_value=self.process)
        self.observe = Mock(return_value=(self.proof, self.operation, 'd' * 64, 'e' * 64))
        self.receive = bind_native_custody_evidence(native_uid=self.uid, release_sha256=self.release,
            observe_root_process=self.selected, observe=self.observe, prior=Mock(return_value=False))
        self.raw = _request(self.release, self.proof.candidate.binding.issue_id, self.operation)
        self.packet = decode(self.raw, limit=65536)
        self.client, self.server = socket.socketpair()
        self.addCleanup(self.client.close)
        self.addCleanup(self.server.close)
        self.enterContext(patch('uif.stokowski_foo_normal_git_custody_evidence.os.geteuid',
                                return_value=self.uid))

    def test_read_exact_current_original(self):
        with patch('uif.stokowski_foo_normal_git_custody_evidence._credentials', return_value=(42, 0)):
            self.assertTrue(self.receive(self.server, self.raw, self.packet))
        result = decode(self.client.recv(65536), limit=65536)
        self.assertEqual(result['operation'], self.operation)
        self.assertEqual(result['record_sha256'], 'd' * 64)
        self.observe.assert_called_once_with(self.proof.candidate.binding.issue_id, self.operation)

    def test_different_root_process_and_changed_service_are_refused(self):
        with patch('uif.stokowski_foo_normal_git_custody_evidence._credentials', return_value=(43, 0)):
            with self.assertRaisesRegex(Hold, 'peer'):
                self.receive(self.server, self.raw, self.packet)
        self.observe.assert_not_called()
        self.selected.side_effect = [self.process, ControlProcessIdentity(43, 'b' * 32)]
        with patch('uif.stokowski_foo_normal_git_custody_evidence._credentials', return_value=(42, 0)):
            with self.assertRaisesRegex(Hold, 'original'):
                self.receive(self.server, self.raw, self.packet)
