import unittest

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold
from uif.quota_handoff import LinearKey
from uif.effect_authority import Scope, SourcePin
from uif.stokowski_cloudflare.ordinary_actor_routing import (
    bind_ordinary_project_actor_routing,
)


def identity(session):
    return AuthorityIdentity('authority', 'a' * 64, 'b' * 64, session)


class OrdinaryProjectActorRoutingTests(unittest.TestCase):
    def setUp(self):
        self.native, self.morgan = identity('native-session'), identity('morgan-session')
        self.routing = bind_ordinary_project_actor_routing(
            projects=('UIF', 'OffMenu', 'CIX', 'CQ'),
            choices={'UIF': 'both', 'OffMenu': 'both', 'CIX': 'morgan', 'CQ': 'neither'},
            native_identity=self.native, morgan_identity=self.morgan,
            revision_sha256='1' * 64)

    def route(self, project, issue='00000000-0000-0000-0000-000000000003'):
        key = LinearKey('00000000-0000-0000-0000-000000000001',
                        '00000000-0000-0000-0000-000000000002', issue)
        return self.routing.for_new_grant(
            project, scope=Scope('repo-id', key),
            source=SourcePin('maldous/' + project.lower(), 'refs/heads/develop',
                             '2' * 40, '3' * 40, '4' * 40),
            reconstruction_sha256='5' * 64, attempt_id='attempt-' + issue[-1])

    def test_maps_protected_operator_choices_to_exact_authenticated_sessions(self):
        uif = self.route('UIF')
        self.assertEqual(uif.primary_session, 'native-session')
        self.assertEqual(uif.worker_sessions, ('morgan-session', 'native-session'))
        self.assertEqual(uif.morgan_dispatch.session_id, 'morgan-session')
        self.assertEqual(self.route('CIX').worker_sessions, ('morgan-session',))
        self.assertEqual(self.route('CQ').worker_sessions, ())
        self.assertIsNone(self.route('CQ').primary_session)
        self.assertIsNone(self.route('CQ').morgan_dispatch)

    def test_morgan_dispatch_is_stable_per_grant_and_distinct_between_issues(self):
        first = self.route('UIF', '00000000-0000-0000-0000-000000000003')
        same = self.route('UIF', '00000000-0000-0000-0000-000000000003')
        other = self.route('UIF', '00000000-0000-0000-0000-000000000004')
        self.assertEqual(first.morgan_dispatch.dispatch_id, same.morgan_dispatch.dispatch_id)
        self.assertNotEqual(first.morgan_dispatch.dispatch_id, other.morgan_dispatch.dispatch_id)

    def test_known_grant_cannot_be_rerouted_by_a_policy_change(self):
        with self.assertRaisesRegex(Hold, 'ordinary_actor_route_existing_grant'):
            self.routing.for_new_grant('UIF', scope=Scope('repo-id', LinearKey(
                '00000000-0000-0000-0000-000000000001',
                '00000000-0000-0000-0000-000000000002',
                '00000000-0000-0000-0000-000000000003')),
                source=SourcePin('maldous/uif', 'refs/heads/develop', '2' * 40, '3' * 40, '4' * 40),
                reconstruction_sha256='5' * 64, attempt_id='attempt-3', existing_grant_sha256='c' * 64)

    def test_refuses_missing_project_choice_or_cross_realm_identity(self):
        with self.assertRaisesRegex(Hold, 'ordinary_actor_routing'):
            bind_ordinary_project_actor_routing(
                projects=('UIF',), choices={}, native_identity=self.native, morgan_identity=self.morgan,
                revision_sha256='1' * 64)
        with self.assertRaisesRegex(Hold, 'ordinary_actor_sessions'):
            bind_ordinary_project_actor_routing(
                projects=('UIF',), choices={'UIF': 'foo'}, native_identity=self.native,
                morgan_identity=AuthorityIdentity('authority', 'c' * 64, 'b' * 64, 'morgan-session'),
                revision_sha256='1' * 64)
