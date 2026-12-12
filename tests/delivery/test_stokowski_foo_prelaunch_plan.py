from dataclasses import replace
from pathlib import Path
import unittest

from uif.effect_authority import LinearKey, Scope, SourcePin
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_prelaunch_plan import render_foo_prelaunch_plan
from uif.stokowski_foo_writable_policy import _approved_foo_plan_from_envelope


class PrelaunchPlan(unittest.TestCase):
    def setUp(self):
        cfg = FooNormalOwnerConfiguration(
            'b'*64, 'c'*64, *(Path('/example') / p for p in ('workspace', 'heads', 'records',
                'stages', 'leaves', 'journal')), OwnerEndpoint(Path('/run/p.sock'), 0),
            OwnerEndpoint(Path('/run/c.sock'), 983), OwnerEndpoint(Path('/run/n.sock'), 1000),
            'control.service')
        scope = Scope('1447590493', LinearKey('670a0a00-5534-469a-86d8-ed1077cd0000',
                     'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0', 'de38ef49-343d-471a-859a-742e1e4fe899'))
        hint = OrdinaryAdmissionCandidate('UIF', scope.key.issue_id, 'd'*64)
        source = CurrentOrdinarySource(SourcePin('maldous/uif', 'develop', '1'*40, '1'*40, '2'*40),
                                       '1'*40, Path('/protected/source.bundle'), 'e'*64)
        self.args = dict(config=cfg, scope=scope, hint=hint, identifier='UIF-42',
                         approved_paths=('docs/one.md',), source=source, worker_session='native-session',
                         coordinator_epoch=1, valid_until=1400, now=1000)

    def render(self, **change):
        return render_foo_prelaunch_plan(**(self.args | change))

    def test_proposal_compiles_exactly_but_is_not_itself_an_approval(self):
        proposal = self.render()
        self.assertEqual(self.render(), proposal)
        self.assertEqual(proposal['schema'], 'uif.foo-unapproved-plan-proposal/1')
        self.assertEqual(proposal['proposed_policy_sha256'], digest(proposal['policy']))
        self.assertNotIn('approved_policy_sha256', proposal)
        c = self.args['config']
        common = dict(hint=self.args['hint'], installation=c.installation_sha256,
                      workspace_root=c.workspace_root, observe_source=lambda _: self.args['source'])
        with self.assertRaisesRegex(Hold, 'policy_pin'):
            _approved_foo_plan_from_envelope(envelope=proposal['policy'], policy_pin='f'*64, **common)
        # A separately reviewed exact digest can be read by the existing production path.
        found = _approved_foo_plan_from_envelope(envelope=proposal['policy'],
            policy_pin=proposal['proposed_policy_sha256'], **common)
        self.assertEqual(found[0].approved_paths, ('docs/one.md',))

    def test_scope_or_source_change_is_not_admissible_as_the_same_proposal(self):
        with self.assertRaisesRegex(Hold, 'scope'):
            self.render(source=replace(self.args['source'], current_develop='3'*40))
        with self.assertRaisesRegex(Hold, 'scope'):
            self.render(now=self.args['valid_until'])
        self.assertNotEqual(self.render()['proposed_policy_sha256'],
                            self.render(approved_paths=('docs/two.md',))['proposed_policy_sha256'])
