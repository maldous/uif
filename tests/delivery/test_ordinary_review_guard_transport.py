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


class CurrentGuardIngressTest(unittest.TestCase):
    def test_only_enrolled_reviewer_and_zero_caller_supplied_launch_fields(self):
        from test_ordinary_foo_review_guard import FixedReviewGuardTest

        fixture = FixedReviewGuardTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        request, _, _ = fixture._native_proof(current=True)
        start = MagicMock(return_value=None)
        endpoint = bridge.bind_current_controller_review_guard_ingress(
            release_sha256='f'*64, profile_sha256=request.reviewer_profile_sha256,
            lookup=MagicMock(return_value=True), start=start, observe=MagicMock(return_value=None))
        packet = {'schema': bridge._CURRENT_SCHEMA, 'action': 'start', 'release_sha256': 'f'*64,
                  'profile_sha256': request.reviewer_profile_sha256, 'request': asdict(request)}
        stream = MagicMock()
        with patch.object(bridge.os, 'getuid', return_value=879), \
             patch.object(bridge.os, 'geteuid', return_value=879), \
             patch.object(bridge, '_peer_equals') as peer, patch.object(bridge, '_read_deadline') as read:
            for invalid in (packet | {'slot': 'c'*64}, packet | {'action': 'prepare'},
                            packet | {'profile_sha256': 'c'*64}):
                read.return_value = wire(invalid)
                with self.assertRaises(Hold):
                    endpoint(stream)
            start.assert_not_called()
            read.return_value = wire(packet)
            peer.side_effect = Hold('wrong peer')
            with self.assertRaisesRegex(Hold, 'wrong peer'):
                endpoint(stream)
            start.assert_not_called()
            peer.side_effect = None
            endpoint(stream)
            peer.assert_called_with(stream, 883)
            start.assert_called_once_with(request)
            self.assertEqual(decode(stream.sendall.call_args.args[0]), {
                'schema': bridge._CURRENT_SCHEMA, 'action': 'start',
                'request_sha256': bridge.digest(asdict(request)), 'result': None})

    def test_client_checks_peer_and_same_original_before_returning_report(self):
        from test_ordinary_foo_review_guard import FixedReviewGuardTest

        fixture = FixedReviewGuardTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        request, _, _ = fixture._native_proof(current=True)
        _, _, observe = bridge.bind_current_controller_review_guard_client(
            endpoint=OwnerEndpoint(Path('/run/disposable-guard/review.sock'), 879),
            reviewer_uid=883, control_uid=879, release_sha256='f'*64,
            profile_sha256=request.reviewer_profile_sha256)
        report = wire({'verdict': 'blocked', 'summary': 'Unresolved check',
                       'routing': {'candidate': request.candidate}}).decode()
        response = {'schema': bridge._CURRENT_SCHEMA, 'action': 'observe',
                    'request_sha256': bridge.digest(asdict(request)), 'result': {
                        'session': 'independent-session', 'report': report}}
        stream = MagicMock()
        with patch.object(bridge.os, 'getuid', return_value=883), \
             patch.object(bridge.os, 'geteuid', return_value=883), \
             patch.object(bridge.socket, 'socket', return_value=stream), \
             patch.object(bridge, '_peer_equals') as peer, patch.object(bridge, '_read_deadline') as read:
            read.return_value = wire(response)
            result = observe(request)
            self.assertEqual(result.request, request)
            self.assertEqual(result.report, response['result']['report'])
            peer.assert_called_once_with(stream.__enter__.return_value, 879)
            request_packet = decode(stream.__enter__.return_value.sendall.call_args.args[0])
            self.assertEqual(request_packet['request'], asdict(request))
            self.assertEqual(set(request_packet), {'action', 'schema', 'request', 'release_sha256', 'profile_sha256'})
            for damaged in (response | {'request_sha256': 'c'*64}, response | {'action': 'start'},
                            response | {'result': {'session': request.author_session_id, 'report': report}},
                            response | {'result': {'session': 'other', 'report': report.replace(request.candidate, 'f'*40)}}):
                read.return_value = wire(damaged)
                with self.subTest(reply=damaged), self.assertRaises(Hold):
                    observe(request)

    def test_current_prefork_wire_is_opt_in_read_only_and_digest_bound(self):
        from test_ordinary_foo_review_guard import FixedReviewGuardTest

        fixture = FixedReviewGuardTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        request, _, _ = fixture._native_proof(current=True)
        site = dict(release_sha256='f'*64, profile_sha256=request.reviewer_profile_sha256)
        endpoint = OwnerEndpoint(Path('/run/disposable-guard/review.sock'), 879)
        client = dict(endpoint=endpoint, reviewer_uid=883, control_uid=879, **site)
        self.assertEqual(len(bridge.bind_current_controller_review_guard_client(**client)), 3)
        *_, proof = bridge.bind_current_controller_review_guard_client(**client, include_prefork=True)
        stream = MagicMock()
        reply = {'schema': bridge._CURRENT_SCHEMA, 'action': 'prefork-absent',
                 'request_sha256': bridge.digest(asdict(request)), 'result': True}
        with patch.object(bridge.os, 'getuid', return_value=883), \
             patch.object(bridge.os, 'geteuid', return_value=883), \
             patch.object(bridge.socket, 'socket', return_value=stream), \
             patch.object(bridge, '_peer_equals'), patch.object(bridge, '_read_deadline') as read:
            read.return_value = wire(reply)
            self.assertTrue(proof(request))
            sent = stream.__enter__.return_value.sendall.call_args.args[0]
            for changes in ({'request_sha256': 'b'*64}, {'result': 1}, {'action': 'lookup'}):
                read.return_value = wire(reply | changes)
                with self.assertRaises(Hold):
                    proof(request)
        start, observe = MagicMock(), MagicMock()
        handlers = dict(**site, lookup=MagicMock(), start=start, observe=observe)
        prefork = MagicMock(return_value=True)
        with patch.object(bridge.os, 'getuid', return_value=879), \
             patch.object(bridge.os, 'geteuid', return_value=879), \
             patch.object(bridge, '_peer_equals') as peer, patch.object(bridge, '_read_deadline', return_value=sent):
            with self.assertRaisesRegex(Hold, 'action'):
                bridge.bind_current_controller_review_guard_ingress(**handlers)(stream)
            bridge.bind_current_controller_review_guard_ingress(**handlers, prefork_absent=prefork)(stream)
            peer.assert_called_with(stream, 883)
            self.assertEqual(decode(stream.sendall.call_args.args[0]), reply)
            prefork.assert_called_once_with(request)
        start.assert_not_called()
        observe.assert_not_called()

    def test_current_retirement_requires_opt_in_and_exact_guard_acknowledgement(self):
        from test_ordinary_foo_review_guard import FixedReviewGuardTest

        fixture = FixedReviewGuardTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        request, _, _ = fixture._native_proof(current=True)
        site = dict(release_sha256='f'*64, profile_sha256=request.reviewer_profile_sha256)
        endpoint = OwnerEndpoint(Path('/run/disposable-guard/review.sock'), 879)
        *_, retire = bridge.bind_current_controller_review_guard_client(
            endpoint=endpoint, reviewer_uid=883, control_uid=879,
            include_prefork=True, include_retirement=True, **site)
        stream = MagicMock()
        reply = {'schema':bridge._CURRENT_SCHEMA, 'action':'retire-prefork',
                 'request_sha256':bridge.digest(asdict(request)), 'result':True}
        with patch.object(bridge.os, 'getuid', return_value=883), \
             patch.object(bridge.os, 'geteuid', return_value=883), \
             patch.object(bridge.socket, 'socket', return_value=stream), \
             patch.object(bridge, '_peer_equals'), patch.object(bridge, '_read_deadline') as read:
            read.return_value = wire(reply)
            self.assertTrue(retire(request))
            sent = stream.__enter__.return_value.sendall.call_args.args[0]
            read.return_value = wire(reply | {'action':'observe'})
            with self.assertRaises(Hold):
                retire(request)
        lookup, start, observe, retire_prefork = [MagicMock() for _ in range(4)]
        retire_prefork.return_value = True
        handlers = dict(**site, lookup=lookup, start=start, observe=observe)
        with patch.object(bridge.os, 'getuid', return_value=879), \
             patch.object(bridge.os, 'geteuid', return_value=879), \
             patch.object(bridge, '_peer_equals') as peer, patch.object(bridge, '_read_deadline', return_value=sent):
            with self.assertRaisesRegex(Hold, 'action'):
                bridge.bind_current_controller_review_guard_ingress(**handlers)(stream)
            bridge.bind_current_controller_review_guard_ingress(**handlers, retire_prefork=retire_prefork)(stream)
            peer.assert_called_with(stream, 883)
            self.assertEqual(decode(stream.sendall.call_args.args[0]), reply)
        retire_prefork.assert_called_once_with(request)
        for callback in (lookup, start, observe):
            callback.assert_not_called()
