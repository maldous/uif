"""Actual RemoteAuthority last-read identity across retained positive stages.

Only project/authority transport replies are fixtures; verification is the real
identity-based ContextVar check, with a newly parsed claim on every read.
"""
import asyncio
from dataclasses import asdict,replace
from types import SimpleNamespace as NS
from unittest import TestCase,IsolatedAsyncioTestCase
from unittest.mock import AsyncMock,Mock
from uif.handoff_store import Hold,digest
from uif.stokowski_cloudflare.remote_authority import RemoteAuthority
from uif.stokowski_normal_delivery_native import install,advance
from uif.stokowski_normal_terminal_completion import build_native_normal_terminal_completion
import test_stokowski_normal_delivery_reclaimed as stage_fixture
import test_stokowski_normal_terminal_completion as terminal_fixture


def strict_remote(identity,claim_for,clock,delegate,*,status=None):
    sample=claim_for();scope=sample.lease.fence.scope
    def request(path,body=None,**kwargs):
        if path=='/v1/claim/read':return asdict(claim_for())
        if path=='/v1/project/read':return {'binding':{'project':'UIF','workspace_id':scope.key.workspace_id,
            'project_id':scope.key.project_id,'repository_id':scope.repository_id,
            'repository':sample.lease.fence.source.repository},'evidence_sha256':'a'*64}
        return delegate(path,body,**kwargs)
    remote=RemoteAuthority(NS(request=request),native=identity,quota_issuer=None,route=None,
        repository_id='legacy-repository',workspace_id=scope.key.workspace_id,
        project_id='legacy-project',clock=clock)
    if status is not None:remote.status=status
    return remote


class ReclaimedStageIdentityTests(TestCase):
    def setUp(self):
        f=self.fixture=stage_fixture.ReclaimedNativeStageTests();f.addCleanup=self.addCleanup;f.setUp()
        old=f.c.remote
        self.remote=strict_remote(old.identity,lambda:f.f.claim,old.clock,old.transport.request,status=old.status)
        f.c.remote=self.remote
        original=f.c.observe_writable_author_workspace
        def metadata(claim,assignment):
            self.assertTrue(self.remote.verify_claim(self.remote.identity,claim))
            return original(claim,assignment)
        f.c.observe_writable_author_workspace=metadata

    def test_review_then_publish_reread_after_equal_object_replaces_original(self):
        f=self.fixture
        first=self.remote.read_claim('UIF',f.issue.id,False)
        second=self.remote.read_claim('UIF',f.issue.id,False)
        self.assertEqual(first,second);self.assertIsNot(first,second)
        self.assertFalse(self.remote.verify_claim(self.remote.identity,first))
        self.assertTrue(self.remote.verify_claim(self.remote.identity,second))
        installed=install(f.c,f.owner,f.issue,None,f.proof)
        self.assertTrue(self.remote.verify_claim(self.remote.identity,installed))
        self.assertFalse(self.remote.verify_claim(self.remote.identity,f.proof.claim))
        for selected in ('review-original','publish-original'):
            prior=self.remote.read_claim('UIF',f.issue.id,False)
            self.remote.read_claim('UIF',f.issue.id,False)
            self.assertFalse(self.remote.verify_claim(self.remote.identity,prior))
            active=advance(f.c,f.proof,selected)
            self.assertEqual(active.attempt_id,selected)
            self.assertTrue(self.remote.verify_claim(self.remote.identity,active))
        self.assertEqual(len(f.stage_bodies),2)

    def test_foreign_current_fence_remains_held_without_advancing(self):
        f=self.fixture;install(f.c,f.owner,f.issue,None,f.proof)
        f.f.claim=replace(f.f.claim,lease=replace(f.f.claim.lease,fence=replace(f.f.claim.lease.fence,lease_id='foreign-live-lease')))
        with self.assertRaises(Hold):advance(f.c,f.proof,'review-original')
        self.assertEqual(f.stage_bodies,[])


class RetiredTerminalIdentityTests(IsolatedAsyncioTestCase):
    async def test_threaded_terminal_capture_authenticates_fresh_objects_in_its_own_context(self):
        await terminal_fixture.NativeReleaseTests.asyncSetUp(self)
        old=self.remote
        self.remote=strict_remote(old.identity,lambda:self.f.claim,old.clock,old.transport.request)
        self.composition.remote=self.remote
        c=self.x.capture
        record={'phase':'complete','terminal_retired':True,'state':'publish','issue_id':self.f.p.hint.issue_id,
            'scope_sha256':self.f.p.hint.scope_sha256,'native_terminal_original':c['terminal_original'],
            'native_terminal_receipt':c['terminal_receipt'],'terminal_readback':{'id':self.f.p.hint.issue_id,'state':'Done'}}
        row={'original':c['terminal_original'],'receipt':c['terminal_receipt'],'settlement_sha256':digest(record),
            'linear_assignment_sha256':c['linear_assignment_sha256'],'deployment_proof':{
                'schema':'uif.retired-terminal-deployment-evidence/1','acceptance':c['acceptance'],'canonical_sha256':c['canonical_sha256']}}
        oldclaim=self.remote.read_claim('UIF',self.f.p.hint.issue_id,False)
        latest=self.remote.read_claim('UIF',self.f.p.hint.issue_id,False)
        self.assertFalse(self.remote.verify_claim(self.remote.identity,oldclaim))
        async def retired(hint,proof):
            # A separate owner read supersedes this event-loop context too.
            current=self.remote.read_claim('UIF',hint.issue_id,False)
            self.assertTrue(self.remote.verify_claim(self.remote.identity,current))
            return row
        capture=build_native_normal_terminal_completion(composition=self.composition,
            publication=NS(read=Mock(return_value=record)),owner=lambda _:self.owner,
            read_retired_terminal=retired,read_deployed_acceptance=AsyncMock(side_effect=AssertionError('duplicate deployment probe')))
        value=await capture(self.f.p.hint)
        self.assertEqual(value['current']['fence'],asdict(self.f.claim.lease.fence))
        self.assertFalse(self.remote.verify_claim(self.remote.identity,oldclaim))
        self.assertFalse(self.remote.verify_claim(self.remote.identity,latest))
