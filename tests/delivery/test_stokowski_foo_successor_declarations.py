from dataclasses import asdict, replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from uif import stokowski_foo_successor_declarations as D
from uif.effect_authority import ClaimFence
from uif.handoff_store import Hold, digest
import test_stokowski_foo_writable_policy as fixtures


class DeclarationTests(TestCase):
    def setUp(self):
        fx = fixtures.FooWritablePolicyTest()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        installation = fx.installation
        approved = fx.approved
        admission = fx.admission
        grant = approved.grant.body()
        hint = fx.hint
        issue = hint.issue_id
        a = admission.assignment
        fence = ClaimFence(a.scope, a.source, 'native-session', 4, 1, 'lease', 'authority', 'a'*64, 'b'*64)
        claim = D.ExactAuthorityClaim('UIF', issue, a.attempts[0], digest(asdict(fence)), 'c'*64,
                                      digest(grant['grant']))
        self.claims = (claim,)
        self.roots = {key:Path('/protected')/key for key in ('control-decisions','native','publisher',
            'admissions','plans','heads','stage','native-source')}
        root = self.roots
        control = dict(installation_sha256=installation, decision_root=str(root['control-decisions']),
            workspace_roots={'UIF':str(fx.root)}, control_uid=900, native_uid=1000,
            release_binding_sha256='2'*64, control_identity={'session_id':'control'})
        name = issue+'.json'
        policy = digest(fx.envelope)
        plan_path = root['plans']/('policy-'+policy+'.json')
        data = asdict(admission) | {'workspace':str(admission.workspace)}
        request = dict(schema='uif.foo-admission-publisher-inbox/1',
                       release_sha256='2'*64, hint=asdict(hint))
        op = digest(request)
        self.receipt = root['publisher']/(op+'.published')
        self.storage = {
            Path('/material'):control,
            root['admissions']/name:dict(schema='uif.foo-writable-native-admission/2',
                installation_sha256=installation, admission=data, policy_sha256=policy,
                decision_sha256=digest(approved.proof())),
            root['heads']/name:dict(schema='uif.foo-control-writable-plan-head/1',
                installation_sha256=installation, issue_id=issue, scope_sha256=hint.scope_sha256,
                policy_path=str(plan_path), policy_sha256=policy),
            plan_path:fx.envelope,
            root['stage']/('head-'+name):dict(schema='uif.foo-normal-stage-policy-head/1',
                installation_sha256=installation, issue_id=issue, scope_sha256=hint.scope_sha256,
                policy_sha256='5'*64),
            root['stage']/('policy-'+'5'*64+'.json'):dict(entries=[{}]),
            root['publisher']/(op+'.request'):request,
            self.receipt:dict(operation=op, admission=digest(data))}
        key = D._plan_key('workspace',approved.checkout.plan)
        original = approved.checkout.preimage()
        principal = D.AuthorityIdentity('authority','a'*64,'b'*64,'native-session')
        leaf = a.claim(principal).request_id+'.author-only-admission'
        self.private = {
            leaf:D.author_admission_record(admission, fence, 'f'*64),
            'ordinary-grant.original':dict(body=grant, control=control['control_identity'],
                                            installation_sha256=installation),
            'ordinary-workspace.original':dict(original, workspace_root=str(fx.root)),
            'ordinary-dispatch.original':dict(key=key,preimage_sha256=digest(original)),
            'ordinary-workspace.prepared':dict(stage='.uif-workspace-aaaaaaaa',
                observation=dict(path=str(fx.root/'.uif-workspace-aaaaaaaa')))}
        self.enterContext(patch.multiple(D, protected_record=self.storage.__getitem__,
            bind_retained_author_source_reader=lambda *_:fx.source,
            read_normal_delivery_stage_entry=lambda **kw:dict(author_grant_sha256=claim.grant_sha256),
            _placement=lambda *args:None, _private=lambda parent,leaf,uid:self.private[leaf]))
        self.enterContext(patch.object(D.os,'listdir',return_value=[leaf]))
        self.locked = True
        self.port = D.bind_foo_successor_declarations(read_exact_claims=lambda:self.claims,
            read_inventory_roots=lambda:(root,fx.root), control_material_path=Path('/material'),
            control_material_sha256=digest(control), installation_sha256=installation,
            verify_owner_exclusion=lambda:self.locked)

    def test_exact_owner_mapping_and_pins(self):
        rows = self.port.roots()
        self.assertEqual(len(rows),10)
        claim, = self.claims
        self.assertEqual({r.operation_id for r in rows}, {claim.operation_id})
        found, = self.port.reservations(((claim.fence_sha256,'1'*64,'2'*64),))
        self.assertEqual(found.replay_fence_sha256,'2'*64)
        self.assertEqual(found.claim_sha256,claim.claim_sha256)
        with self.assertRaisesRegex(Hold,'journal'):
            self.port.reservations(())

    def test_changed_grant_fence_or_duplicate_refused(self):
        claim, = self.claims
        for field in ('fence_sha256','grant_sha256','operation_id'):
            self.claims = (replace(claim,**{field:'0'*64}),)
            with self.assertRaises(Hold):
                self.port.roots()
        self.claims = (claim, claim)
        with self.assertRaisesRegex(Hold,'claims'):
            self.port.roots()

    def test_owner_receipt_is_required(self):
        del self.storage[self.receipt]
        with self.assertRaisesRegex(Hold,'unavailable'):
            self.port.roots()

    def test_unrelated_control_identity_refused(self):
        self.private['ordinary-grant.original']['control'] = {'session_id':'someone-else'}
        with self.assertRaisesRegex(Hold,'control'):
            self.port.roots()

    def test_empty_only_when_verified(self):
        self.claims = ()
        self.assertEqual(self.port.roots(),())
        self.locked = False
        with self.assertRaisesRegex(Hold,'exclusion'):
            self.port.roots()

    def test_closed_marker_set_requires_control_candidate_and_two_original_advances(self):
        from hashlib import sha256
        from uif.stokowski_foo_held_authority_readback import ClosedAuthorityClaim
        from dataclasses import dataclass

        @dataclass(frozen=True)
        class Assignment:
            issue: str

        grant = Assignment('issue')
        marker = {'fence': {'lease_id':'exact'}}
        provider = {'author_workspace_receipt':'receipt'}
        key = sha256(b'receipt').hexdigest()
        intent = dict(schema='uif.native-normal-candidate-intent/1', key=key, fence=marker['fence'],
                      assignment_sha256=digest(asdict(grant)), provider_sha256=digest(provider))
        binding = dict(issue_id='issue')
        candidate = dict(schema='uif.native-normal-candidate/1',intent=intent,provider=provider,binding=binding)
        advances = tuple((c*64,digest({'id':c})) for c in ('1','2'))
        closed = ClosedAuthorityClaim('UIF','issue','first','a'*64,'b'*64,'c'*64,'d'*64,
                                      'e'*64,'f'*64,advances,(),digest(binding),key)
        members = {closed.request_id+'.author-only-admission':marker,
                   key+'.normal-candidate':candidate, key+'.normal-candidate.intent':intent,
                   **{name+'.normal-delivery-attempt':{'id':name[0]} for name,_ in advances}}
        self.private.update(members)
        def read():
            return D._closed_files(closed,Path('/journal'),marker,1000,grant)
        with patch.object(D.os,'listdir',side_effect=lambda _:list(members)):
            self.assertEqual(read(),tuple(sorted(members)))
            members['extra'] = {}
            with self.assertRaisesRegex(Hold,'extra'):
                read()
            del members['extra']
            candidate['binding'] = {'issue_id':'other'}
            with self.assertRaisesRegex(Hold,'candidate'):
                read()
