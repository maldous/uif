"""Source-free accepted review keeps its claim for the native publish agent."""
import asyncio
from contextlib import contextmanager
from dataclasses import asdict, replace
from hashlib import sha256
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

import test_native_remote_authority as fixture
from uif.effect_authority import Operation
from uif.handoff_store import Hold, wire
from uif.stokowski_cloudflare.native_composition import (
    _COMMENT_SLOTS, _retain_handoff_original, install_sinks, workspace_recovery_digest)
from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable


class NativeSourceFreePublicationTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.case=fixture.RealCheckoutTest();self.case.setUp();self.addCleanup(self.case.doCleanups)
        self.native=self.case.c
        self.issue=self.case.issue
        self.author='cf-intake-fixture-investigate';self.reviewer=self.author+'-auto-review'
        self.case.grant=replace(self.case.grant,attempts=('cf-intake-fixture-assess',self.author,self.reviewer,'publish'))
        self.claim=replace(fixture.RECORD,attempt_id=self.reviewer,
            lease=replace(fixture.RECORD.lease,fence=replace(fixture.FENCE,source=self.case.grant.source)))
        self.case.item.update(fresh_assessment={'attempt_id':self.case.grant.attempts[0]},
                              review_of={self.reviewer:self.author})
        self.case.item['workspace_binding']['original_claim_id']=self.case.grant.claim(self.case.r.identity).request_id
        self.owner,self.module=self.owner_fixture()
        self.native.record_settled=Mock()
        self.native.prepare_handoff=Mock()
        self.native.receive_publisher=AsyncMock(return_value=False)

    def owner_fixture(self):
        async def unused(*args,**kwargs):return None
        async def settle(owner,issue,attempt):
            attempt.settlement_record['phase']='complete'
            return True
        Owner=type('Owner',(),{**dict.fromkeys(_COMMENT_SLOTS,unused),
            '_reconcile':unused,'_resume_settlement':settle})
        owner=Owner()
        owner.cfg=self.case.owner.cfg
        owner.project_name='OffMenu'
        owner.running={};owner._tasks={}
        self.native.current=Mock(return_value=self.claim)
        owner._settlement_path=lambda issue:self.case.path
        owner._states_for=lambda issue:{'publish':SimpleNamespace(publication={'role':'publish'}),
            'independent-review':SimpleNamespace(publication={'role':'review'})}
        owner._delivery_authority=lambda destination:destination
        self.selected={'binding':{'kind':'source-free'},'accepted_review':{'routing':{}}}
        owner._accepted_publication=AsyncMock(side_effect=lambda *args:self.selected)
        @contextmanager
        def context(*args):yield self.case.grant,self.claim
        self.native.settlement_context=context
        module=SimpleNamespace(Orchestrator=Owner,LinearClient=object,
            publication_mod=SimpleNamespace(RECORD='.stokowski/publication.json',read=lambda *args:self.selected),logger=Mock())
        install_sinks(module,self.native)
        return owner,module

    def attempt(self):
        return SimpleNamespace(state_name='independent-review',settlement_record={
            'phase':'transition','target':'publish','run':1})

    async def test_source_free_review_preserves_active_claim_and_private_postimage(self):
        attempt=self.attempt()
        self.assertTrue(await self.owner._resume_settlement(self.issue,attempt))
        self.assertEqual(attempt.settlement_record['phase'],'complete')
        self.owner._accepted_publication.assert_awaited_once()
        self.native.prepare_handoff.assert_not_called()
        self.native.receive_publisher.assert_not_awaited()
        self.native.record_settled.assert_not_called()
        self.assertEqual(self.native._private_postimages[self.issue.id],workspace_recovery_digest(self.case.path))
        self.assertFalse(tuple(self.case.path.glob('.git/uif-original-effects/*.settled')))
        self.assertFalse(tuple(self.case.path.glob('.git/uif-original-effects/*.receiving')))

    async def test_git_review_still_uses_existing_sole_publisher(self):
        self.case.item.pop('fresh_assessment')
        self.selected={'binding':{'kind':'git'}}
        self.assertTrue(await self.owner._resume_settlement(self.issue,self.attempt()))
        self.native.prepare_handoff.assert_called_once()
        self.native.receive_publisher.assert_awaited_once()
        self.native.record_settled.assert_not_called()

    async def test_hidden_source_overlay_never_falls_through_source_free_continuation(self):
        self.case.item['source_overlays']={'investigate':{'private':'fixture'}}
        self.assertTrue(await self.owner._resume_settlement(self.issue,self.attempt()))
        self.native.prepare_handoff.assert_called_once()
        self.native.receive_publisher.assert_awaited_once()
        self.native.record_settled.assert_not_called()

    def tracking_fixture(self):
        author='cf-intake-fixture-investigate';reviewer=author+'-auto-review'
        grant=replace(self.case.grant,attempts=('cf-intake-fixture-assess',author,reviewer,'publish'))
        claim=replace(fixture.RECORD,attempt_id=reviewer,
            lease=replace(fixture.RECORD.lease,fence=replace(fixture.FENCE,source=grant.source)))
        self.case.item.update(review_of={reviewer:author},fresh_assessment={'attempt_id':grant.attempts[0]})
        self.native._running.set((grant,claim));self.native.assignment=lambda *args:grant
        self.native.current=Mock(return_value=claim);self.native._verified_terminal=Mock()
        self.native._slot.set('_announce_publish_state')
        effects={};sends=[]
        def request(path,data,**kwargs):
            operation=data['operation']
            if path=='/v1/linear/receipt':return effects.get(operation['original_id'])
            if path=='/v1/linear/comment':
                sends.append(data)
                result={'id':fixture.ISSUE,'receipt_sha256':'d'*64}
                effects[operation['original_id']]=result
                raise AuthorityUnavailable('lost committed marker reply')
            self.fail(path)
        self.case.r.transport.request=request
        return author,reviewer,grant,claim,effects,sends

    def marker(self,state='publish',timestamp='2030-01-11T12:00:00+00:00'):
        return ('<!-- stokowski:state {"state": "'+state+'", "run": 1, "timestamp": "'+timestamp+'", '
                '"workflow": "offmenu"} -->\n\n**[Stokowski]** Entering state: **'+state+'** (run 1) · workflow `offmenu`')

    async def test_publish_marker_has_stable_distinct_original_and_lost_reply_recovery(self):
        author,reviewer,grant,claim,effects,sends=self.tracking_fixture()
        earlier=self.native._linear_operation(claim.lease.fence,reviewer,'_announce_state','comment',
            {'body':self.marker('independent-review')})
        self.native.retained_linear(earlier)
        saved=(self.case.path/'.git/uif-original-effects'/(earlier.original_id+'.linear')).read_bytes()
        self.assertTrue(self.native.linear('comment',self.issue.id,{'body':self.marker()}))
        self.assertTrue(self.native.linear('comment',self.issue.id,{'body':self.marker(timestamp='2030-01-11T12:00:05+00:00')}))
        self.assertEqual(len(sends),1)
        self.assertNotEqual(sends[0]['operation']['original_id'],earlier.original_id)
        self.assertEqual((self.case.path/'.git/uif-original-effects'/(earlier.original_id+'.linear')).read_bytes(),saved)

    async def test_cold_review_announcement_readback_marks_existing_native_state(self):
        author,reviewer,grant,claim,effects,sends=self.tracking_fixture()
        owner=SimpleNamespace(project_name='OffMenu',_issue_state_runs={self.issue.id:1},
            _issue_current_state={self.issue.id:'independent-review'},running={},completed=set(),
            pool=SimpleNamespace(is_paused=lambda project:False),_announced_states=set(),
            _workflow_name_for=lambda issue:'offmenu')
        body=self.marker('independent-review')
        operation=self.native._linear_operation(claim.lease.fence,author,'_announce_review_state','comment',{'body':body})
        saved={'schema':'uif.marked-review-continuation/1','fence':asdict(claim.lease.fence),'attempt_id':author,
            'tracking_body':body,'tracking_operation':asdict(operation),'settlement':{'run':1,
                'scope_sha256':grant.scope_sha256,'issue_id':self.issue.id,'event':'complete','target':'independent-review'}}
        _retain_handoff_original(self.case.path/'.git/uif-original-effects',operation.original_id+'.review-continuation',wire(saved),64000)
        effects[operation.original_id]={'id':fixture.ISSUE,'receipt_sha256':'d'*64}
        original=self.case.r.transport.request
        def request(path,data,**kwargs):
            if path=='/v1/review/read':
                return {'checkpoint_kind':'source-free-binding/1','fence':asdict(claim.lease.fence),
                    'candidate':{'review_attempt_id':reviewer,'author_attempt_id':author,'issue_id':self.issue.id,
                        'scope_sha256':grant.scope_sha256,'source':asdict(grant.source),'candidate_tree':None}}
            return original(path,data,**kwargs)
        self.case.r.transport.request=request
        self.native._restore_review_announcement(owner,self.issue,grant,claim,{'attempt':reviewer},self.case.path)
        self.assertIn((self.issue.id,'independent-review',1),owner._announced_states)
        self.assertEqual(sends,[])

    async def test_legacy_transient_read_retains_original_receiving_marker_before_read(self):
        self.case.item.pop('fresh_assessment')
        from uif.stokowski_cloudflare.native_composition import NativeComposition
        self.selected={'binding':{'kind':'git'}}
        self.native.prepare_handoff=NativeComposition.prepare_handoff.__get__(self.native)
        self.native.receive_publisher=NativeComposition.receive_publisher.__get__(self.native)
        key=self.case.grant.claim(self.case.r.identity).request_id
        marker=self.case.path/'.git/uif-original-effects'/(key+'.receiving')
        async def unavailable(*args):
            self.assertTrue(marker.is_file())
            raise AuthorityUnavailable('transient accepted publisher read')
        self.owner._accepted_publication=AsyncMock(side_effect=unavailable)
        attempt=self.attempt()
        self.assertTrue(await self.owner._resume_settlement(self.issue,attempt))
        original=marker.read_bytes()
        self.assertEqual(attempt.settlement_record['phase'],'complete')
        self.owner._accepted_publication.assert_awaited_once()
        self.assertEqual(marker.read_bytes(),original)
        self.assertFalse(marker.with_suffix('.received').exists())
        self.native.record_settled.assert_not_called()

    async def test_source_free_transient_read_retains_completed_private_bytes_without_release(self):
        self.owner._accepted_publication=AsyncMock(side_effect=AuthorityUnavailable('transient acceptance'))
        self.native._private_postimages[self.issue.id]='old snapshot'
        attempt=self.attempt()
        self.assertTrue(await self.owner._resume_settlement(self.issue,attempt))
        self.assertEqual(attempt.settlement_record['phase'],'complete')
        self.assertEqual(self.native._private_postimages[self.issue.id],workspace_recovery_digest(self.case.path))
        self.native.prepare_handoff.assert_not_called()
        self.native.receive_publisher.assert_not_awaited()
        self.native.record_settled.assert_not_called()

    async def test_protected_local_record_unavailable_never_creates_legacy_receiving_or_settled(self):
        from uif.stokowski_cloudflare.native_composition import NativeComposition
        self.module.publication_mod.read=Mock(side_effect=OSError('transient LOCAL record read'))
        self.native.prepare_handoff=NativeComposition.prepare_handoff.__get__(self.native)
        self.native.receive_publisher=NativeComposition.receive_publisher.__get__(self.native)
        self.assertTrue(await self.owner._resume_settlement(self.issue,self.attempt()))
        self.module.publication_mod.read.assert_not_called()
        self.owner._accepted_publication.assert_awaited_once()
        self.assertFalse(tuple(self.case.path.glob('.git/uif-original-effects/*.receiving')))
        self.assertFalse(tuple(self.case.path.glob('.git/uif-original-effects/*.settled')))
        self.native.record_settled.assert_not_called()

    async def test_wrong_protected_review_edge_keeps_legacy_prepare_before_receive(self):
        self.case.item['review_of'][self.reviewer]='other-author'
        self.assertTrue(await self.owner._resume_settlement(self.issue,self.attempt()))
        self.native.prepare_handoff.assert_called_once()
        self.native.receive_publisher.assert_awaited_once()
        self.owner._accepted_publication.assert_not_awaited()
