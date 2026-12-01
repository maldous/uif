from dataclasses import replace
from pathlib import Path
import socket
import unittest
from unittest.mock import MagicMock, Mock, patch

from uif.handoff_store import Hold, decode, wire
from uif.stokowski_cloudflare import ordinary_review_read_transport as bridge
from test_ordinary_review_evidence import OrdinaryReviewEvidenceTest


class ReviewerReadTest(unittest.TestCase):
    def setUp(self):
        self.case = OrdinaryReviewEvidenceTest()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.release = 'e'*64
        self.custody = bridge.ReviewCustody(Path('/fixture/reviewer'),self.case.reviewer,883,1000)
        self.ingress = bridge.bind_reviewer_verdict_read_ingress(custody=self.custody,
            control_uid=901,release_sha256=self.release)
        self.client = bridge.bind_reviewer_verdict_read_client(endpoint=bridge.OwnerEndpoint(
            Path('/fixture/verdict.sock'),883),reviewer=self.case.reviewer,control_uid=901,
            release_sha256=self.release)
        self.observer = Mock(return_value=self.case.approval)

    def response(self, raw, wrong_peer=False):
        stream = MagicMock(family=socket.AF_UNIX,type=socket.SOCK_STREAM)
        with patch.object(bridge.os,'geteuid',return_value=883), \
             patch.object(bridge,'_read_deadline',return_value=raw), \
             patch.object(bridge,'_peer_equals',side_effect=Hold('wrong peer') if wrong_peer else None), \
             patch.object(bridge,'observe_review_verdict',self.observer):
            self.ingress(stream)
        return stream.sendall.call_args.args[0]

    def read(self, raw):
        with patch.object(bridge.os,'geteuid',return_value=901), \
             patch.object(bridge.socket,'socket'),patch.object(bridge,'_peer_equals'), \
             patch.object(bridge,'_read_deadline',return_value=raw):
            return self.client(self.case.signal)

    def test_exact_negative_and_absent_are_not_promoted(self):
        sent = bridge._request(self.release,self.case.signal)
        self.assertEqual(self.read(self.response(sent)),self.case.approval)
        self.observer.return_value = replace(self.case.approval,accepted=False)
        self.assertFalse(self.read(self.response(sent)).accepted)
        self.observer.return_value = None
        self.assertIsNone(self.read(self.response(sent)))

    def test_foreign_peer_release_or_verdict_are_rejected(self):
        sent = bridge._request(self.release,self.case.signal)
        with self.assertRaisesRegex(Hold,'wrong peer'):
            self.response(sent,wrong_peer=True)
        with self.assertRaises(Hold):
            self.response(bridge._request('a'*64,self.case.signal))
        self.observer.assert_not_called()
        value = decode(self.response(sent))
        value['verdict']['reviewer']['session_id'] = 'foreign'
        with self.assertRaisesRegex(Hold,'verdict'):
            self.read(wire(value))
