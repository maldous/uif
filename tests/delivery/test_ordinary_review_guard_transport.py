from dataclasses import asdict
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from uif.handoff_store import Hold, decode, wire
from uif.stokowski_cloudflare import ordinary_review_guard_transport as bridge
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationRequest
from test_ordinary_review_evidence import OrdinaryReviewEvidenceTest


class ControllerReviewGuardTransportTest(unittest.TestCase):
    def setUp(self):
        case = OrdinaryReviewEvidenceTest()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.request = ReviewEvaluationRequest('1' * 64, '2' * 64, case.signal,
                                               case.reviewer, 'b' * 64)
        self.endpoint = OwnerEndpoint(Path('/run/test-controller-review-guard.sock'), 879)

    def test_prefork_client_is_opt_in_and_has_a_distinct_boolean_reply(self):
        default = bridge.bind_controller_review_guard_client(
            endpoint=self.endpoint, reviewer_uid=883, control_uid=879,
            release_sha256='a' * 64, profile_sha256='b' * 64)
        self.assertEqual(len(default), 3)
        _, _, _, observe_prefork = bridge.bind_controller_review_guard_client(
            endpoint=self.endpoint, reviewer_uid=883, control_uid=879,
            release_sha256='a' * 64, profile_sha256='b' * 64, include_prefork=True)
        response = wire({'schema': 'uif.foo-review-guard/1', 'prepared': None,
                         'projection': None, 'prefork': True})
        raw_socket = MagicMock()
        connection = raw_socket.__enter__.return_value
        with patch.object(bridge.socket, 'socket', return_value=raw_socket), \
             patch.object(bridge, '_peer_equals'), \
             patch.object(bridge, '_read_deadline', return_value=response):
            self.assertTrue(observe_prefork(self.request))
        sent = decode(connection.sendall.call_args.args[0])
        self.assertEqual(sent['action'], 'observe-prefork')
        self.assertEqual(sent['current'], None)

    def test_ingress_exposes_prefork_only_when_the_controller_supplies_it(self):
        observed = MagicMock(return_value=False)
        ingress = bridge.bind_controller_review_guard_ingress(
            control_uid=879, reviewer_uid=883, release_sha256='a' * 64,
            profile_sha256='b' * 64, prepare=MagicMock(), observe=MagicMock(),
            start=MagicMock(), observe_prefork=observed)
        body = bridge._request({'schema': 'uif.foo-review-guard/1',
            'release_sha256': 'a' * 64, 'profile_sha256': 'b' * 64,
            'action': 'observe-prefork', 'request': asdict(self.request),
            'current': None})
        stream = MagicMock()
        with patch.object(bridge.os, 'geteuid', return_value=879), \
             patch.object(bridge, '_peer_equals'), \
             patch.object(bridge, '_read_deadline', return_value=body):
            ingress(stream)
        self.assertEqual(decode(stream.sendall.call_args.args[0])['prefork'], False)
        observed.assert_called_once_with(self.request)

    def test_resume_is_separate_from_start_and_requires_enrolled_controller_binding(self):
        start = MagicMock()
        resume = MagicMock(return_value=None)
        binding = dict(control_uid=879, reviewer_uid=883, release_sha256='a' * 64,
                       profile_sha256='b' * 64, prepare=MagicMock(), observe=MagicMock(),
                       start=start, observe_prefork=MagicMock(return_value=True))
        unmounted = bridge.bind_controller_review_guard_ingress(**binding)
        enrolled = bridge.bind_controller_review_guard_ingress(**binding, resume_prefork=resume)
        body = bridge._request({'schema': 'uif.foo-review-guard/1',
            'release_sha256': 'a' * 64, 'profile_sha256': 'b' * 64,
            'action': 'resume-prefork', 'request': asdict(self.request), 'current': None})
        stream = MagicMock()
        with patch.object(bridge.os, 'geteuid', return_value=879), \
             patch.object(bridge, '_peer_equals') as peer, \
             patch.object(bridge, '_read_deadline', return_value=body):
            with self.assertRaisesRegex(Hold, 'transport_prefork'):
                unmounted(stream)
            enrolled(stream)
        peer.assert_called_with(stream, 883)
        resume.assert_called_once_with(self.request)
        start.assert_not_called()
        self.assertEqual(decode(stream.sendall.call_args.args[0]),
                         {'schema': 'uif.foo-review-guard/1', 'prepared': None, 'projection': None})
